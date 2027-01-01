# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.

import logging
import warnings
from typing import Any

import diskcache

from hamilton import driver, graph_types, lifecycle, node
from hamilton.lifecycle.default import get_node_version, hash_node_version

logger = logging.getLogger(__name__)


def _bytes_to_mb(kb: int) -> float:
    return kb / (1024**2)


def _create_tag(node_name: str, node_hash: str) -> str:
    """Differs from the former tag `name.hash`, whose results have a key without the node name."""
    return f"{node_name}:{node_hash}"


def evict_all_except(nodes_to_keep: dict[str, node.Node], cache: diskcache.Cache) -> int:
    """Evicts all nodes and node version except those passed.
    Remaining nodes may have multiple entries for different input values

    Run it while no driver is executing against the same cache: the node history is read,
    evicted and rewritten as separate steps, like the adapter itself does after each run.
    """
    nodes_history: dict[str, list[str]] = cache.get(
        key=DiskCacheAdapter.nodes_history_key, default=dict()
    )  # type: ignore

    new_nodes_history = dict()
    eviction_counter = 0
    for node_name, history in nodes_history.items():
        if len(history) < 1:
            continue

        # a hash appears once per cache miss, so a node run with several inputs repeats it
        hashes_to_evict = list(dict.fromkeys(history))
        if node_name in nodes_to_keep.keys():
            node_to_keep = nodes_to_keep[node_name]
            # decorators can replace the callable, so hash the same function as `HamiltonNode.version`
            source_function = (node_to_keep.originating_functions or (node_to_keep.callable,))[0]
            hash_to_keep = hash_node_version(
                graph_types.hash_function_source(source_function), node_to_keep.callable
            )
            # the current version may have no cached results yet, e.g. right after an edit
            if hash_to_keep in hashes_to_evict:
                hashes_to_evict.remove(hash_to_keep)
                new_nodes_history[node_name] = [hash_to_keep]
                # results stored before the key had the node name can't be read anymore
                if cache.evict(tag=f"{node_name}.{hash_to_keep}"):
                    eviction_counter += 1

        for hash_to_evict in hashes_to_evict:
            cache.evict(tag=f"{node_name}.{hash_to_evict}")
            cache.evict(tag=_create_tag(node_name, hash_to_evict))
            eviction_counter += 1

    cache.set(key=DiskCacheAdapter.nodes_history_key, value=new_nodes_history)
    return eviction_counter


def evict_all_except_driver(dr: driver.Driver) -> dict:
    """Wrap the utility `evict_all_except` to receive a driver.Driver object"""
    cache_hooks = [
        adapter for adapter in dr.adapter.adapters if isinstance(adapter, DiskCacheAdapter)
    ]

    if len(cache_hooks) == 0:
        raise AssertionError("0 `h_diskcache.CacheHook` defined for this Driver")
    elif len(cache_hooks) > 1:
        raise AssertionError(">1 `h_diskcache.CacheHook` defined for this Driver")

    cache: diskcache.Cache = cache_hooks[0].cache
    volume_before = cache.volume()
    eviction_counter = evict_all_except(nodes_to_keep=dr.graph.nodes, cache=cache)
    volume_after = cache.volume()
    volume_difference = volume_before - volume_after

    logger.info(f"Evicted: {_bytes_to_mb(volume_difference):.2f} MB")
    logger.debug(f"Evicted {eviction_counter} entries")
    logger.debug(f"Cache size after: {_bytes_to_mb(volume_after):.2f} MB")

    return dict(
        evicted_size_mb=_bytes_to_mb(volume_difference),
        eviction_counter=eviction_counter,
        size_after=_bytes_to_mb(volume_after),
    )


MAX_KWARGS_REPR_LENGTH = 200


class DiskCacheAdapter(
    lifecycle.NodeExecutionHook,
    lifecycle.GraphExecutionHook,
    lifecycle.NodeExecutionMethod,
):
    nodes_history_key: str = "_nodes_history"

    def __init__(
        self, cache_vars: list[str] | None = None, cache_path: str = ".", **cache_settings
    ):
        self.cache_vars = cache_vars or []
        self.cache_path = cache_path
        self.cache = diskcache.Cache(directory=cache_path, **cache_settings)
        self.nodes_history: dict[str, list[str]] = self.cache.get(
            key=DiskCacheAdapter.nodes_history_key, default=dict()
        )  # type: ignore
        self.used_nodes_hash: dict[str, str] = dict()
        self.nodes_version: dict[str, str | None] = dict()
        self._bound_versions: dict[str, tuple[Any, str]] = dict()

        warnings.warn(
            "The `DiskCacheAdapter` is deprecated and will be removed in Hamilton 2.0. "
            "Consider enabling the core caching feature via `Builder.with_cache()`. "
            "This might not be 1-to-1 replacement, so please reach out if there are missing features. "
            "See https://hamilton.apache.org/concepts/caching/ to learn more.",
            FutureWarning,
            stacklevel=2,
        )

    def run_before_graph_execution(self, *, graph: graph_types.HamiltonGraph, **kwargs):
        """Set cache_vars to all nodes if not specified, and store the version of cached nodes"""
        if self.cache_vars == []:
            self.cache_vars = [n.name for n in graph.nodes]
        self._bound_versions = {}
        cache_vars = set(self.cache_vars)
        self.nodes_version = {n.name: n.version for n in graph.nodes if n.name in cache_vars}

    def run_to_execute_node(
        self, *, node_name: str, node_callable: Any, node_kwargs: dict[str, Any], **kwargs
    ):
        """Create hash key then use cached value if exist"""
        if node_name not in self.cache_vars:
            return node_callable(**node_kwargs)

        # The callable of a decorated node can be a wrapper that several nodes share. The version
        # comes from the function the user wrote.
        node_hash = self.nodes_version.get(node_name) or graph_types.hash_function_source(
            node_callable
        )
        node_hash = get_node_version(self._bound_versions, node_name, node_hash, node_callable)
        self.used_nodes_hash[node_name] = node_hash
        cache_key = (node_name, node_hash, *node_kwargs.items())

        from_cache = self.cache.get(key=cache_key, default=None)
        if from_cache is not None:
            if logger.isEnabledFor(logging.DEBUG):
                node_kwargs_string = repr(node_kwargs)
                if len(node_kwargs_string) > MAX_KWARGS_REPR_LENGTH:  # limit size of log
                    node_kwargs_string = node_kwargs_string[0:MAX_KWARGS_REPR_LENGTH] + "..."
                logger.debug(f"{node_name} {node_kwargs_string}: from cache")
            return from_cache

        if logger.isEnabledFor(logging.DEBUG):
            node_kwargs_string = repr(node_kwargs)
            if len(node_kwargs_string) > MAX_KWARGS_REPR_LENGTH:  # limit size of log
                node_kwargs_string = node_kwargs_string[0:MAX_KWARGS_REPR_LENGTH] + "..."
            logger.debug(f"{node_name} {node_kwargs_string}: executed")
        self.nodes_history[node_name] = self.nodes_history.get(node_name, []) + [node_hash]
        return node_callable(**node_kwargs)

    def run_after_node_execution(self, *, node_name: str, node_kwargs: dict, result: Any, **kwargs):
        if node_name not in self.cache_vars:
            return

        node_hash = self.used_nodes_hash[node_name]
        cache_key = (node_name, node_hash, *node_kwargs.items())
        cache_tag = _create_tag(node_name, node_hash)
        # only adds if key doesn't exist
        self.cache.add(key=cache_key, value=result, tag=cache_tag)

    def run_after_graph_execution(self, *args, **kwargs):
        self.cache.set(key=DiskCacheAdapter.nodes_history_key, value=self.nodes_history)
        logger.info(f"Cache size: {_bytes_to_mb(self.cache.volume()):.2f} MB")
        self.cache.close()

    def run_before_node_execution(self, *args, **kwargs):
        pass
