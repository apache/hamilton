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

import functools
import inspect
import pathlib
from unittest import mock

import numpy as np
import pytest

from hamilton import ad_hoc_utils, driver, graph_types, node
from hamilton.lifecycle import default
from hamilton.plugins import h_diskcache


def _callable_to_node(callable) -> node.Node:
    return node.Node(
        name=callable.__name__,
        typ=inspect.signature(callable).return_annotation,
        callabl=callable,
    )


@pytest.fixture()
def hook(tmp_path: pathlib.Path):
    return h_diskcache.DiskCacheAdapter(cache_path=str(tmp_path.resolve()))


@pytest.fixture()
def node_a():
    """Default function implementation"""

    def A(external_input: int) -> int:
        return external_input % 7

    return _callable_to_node(A)


@pytest.fixture()
def node_a_body():
    """The function A() has modulo 5 instead of 7"""

    def A(external_input: int) -> int:
        return external_input % 5

    return _callable_to_node(A)


@pytest.fixture()
def node_a_docstring():
    """The function A() has a docstring"""

    def A(external_input: int) -> int:
        """This one has a docstring"""
        return external_input % 7

    return _callable_to_node(A)


def test_set_result(hook: h_diskcache.DiskCacheAdapter, node_a: node.Node):
    """Hook sets value and assert value in cache"""
    node_hash = graph_types.hash_source_code(node_a.callable, strip=True)
    node_kwargs = dict(external_input=7)
    cache_key = (node_a.name, node_hash, *node_kwargs.items())
    result = 2

    hook.cache_vars = [node_a.name]
    # used_nodes_hash would be set by run_to_execute() hook
    hook.used_nodes_hash[node_a.name] = node_hash
    hook.run_after_node_execution(
        node_name=node_a.name,
        node_kwargs=node_kwargs,
        result=result,
    )

    # run_to_execute_node() hook would get cache
    assert hook.cache.get(key=cache_key) == result


def test_get_result(hook: h_diskcache.DiskCacheAdapter, node_a: node.Node):
    """Hooks get value and assert cache hit"""
    node_hash = graph_types.hash_source_code(node_a.callable, strip=True)
    node_kwargs = dict(external_input=7)
    result = 2
    cache_key = (node_a.name, node_hash, *node_kwargs.items())

    hook.cache_vars = [node_a.name]
    # run_after_node_execution() would set cache
    hook.cache.set(key=cache_key, value=result)
    hook.cache.stats(enable=True, reset=True)
    hook.run_to_execute_node(
        node_name=node_a.name,
        node_kwargs=node_kwargs,
        node_callable=node_a.callable,
    )

    # 1 hit, 0 miss
    assert hook.cache.stats() == (1, 0)


def test_append_nodes_history(
    hook: h_diskcache.DiskCacheAdapter,
    node_a: node.Node,
    node_a_body: node.Node,
):
    """Assert the CacheHook.nodes_history is growing;
    doesn't check for commit to cache
    """
    node_name = "A"
    node_kwargs = dict(external_input=7)
    hook.cache_vars = [node_a.name]

    # node version 1
    hook.used_nodes_hash[node_name] = graph_types.hash_source_code(node_a.callable, strip=True)
    hook.run_to_execute_node(
        node_name=node_name,
        node_kwargs=node_kwargs,
        node_callable=node_a.callable,
    )

    # check history
    assert len(hook.nodes_history.get(node_name, [])) == 1

    # node version 2
    hook.used_nodes_hash[node_name] = graph_types.hash_source_code(node_a_body.callable, strip=True)
    hook.run_to_execute_node(
        node_name=node_name,
        node_kwargs=node_kwargs,
        node_callable=node_a_body.callable,
    )

    assert len(hook.nodes_history.get(node_name, [])) == 2


def test_commit_nodes_history(hook: h_diskcache.DiskCacheAdapter):
    """Commit node history to cache"""
    hook.nodes_history = dict(A=["hash_1", "hash_2"])

    hook.run_after_graph_execution()

    assert hook.cache.get(h_diskcache.DiskCacheAdapter.nodes_history_key) == hook.nodes_history


def test_evict_all_except(
    hook: h_diskcache.DiskCacheAdapter,
    node_a: node.Node,
    node_a_body: node.Node,
):
    """Check utility function to evict all except passed nodes"""
    node_a_hash = graph_types.hash_source_code(node_a.callable, strip=True)
    node_a_body_hash = graph_types.hash_source_code(node_a_body.callable, strip=True)
    hook.cache[h_diskcache.DiskCacheAdapter.nodes_history_key] = dict(
        A=[node_a_hash, node_a_body_hash]
    )

    eviction_counter = h_diskcache.evict_all_except(nodes_to_keep=dict(A=node_a), cache=hook.cache)

    assert eviction_counter == 1
    assert hook.cache[h_diskcache.DiskCacheAdapter.nodes_history_key] == dict(A=[node_a_hash])


def test_evict_from_driver(
    hook: h_diskcache.DiskCacheAdapter,
    node_a: node.Node,
    node_a_body: node.Node,
):
    """Check utility function to evict all except driver"""
    node_a_hash = graph_types.hash_source_code(node_a.callable, strip=True)
    node_a_body_hash = graph_types.hash_source_code(node_a_body.callable, strip=True)
    hook.cache[h_diskcache.DiskCacheAdapter.nodes_history_key] = dict(
        A=[node_a_hash, node_a_body_hash]
    )
    module = ad_hoc_utils.create_temporary_module(node_a.callable)
    dr = driver.Builder().with_modules(module).with_adapters(hook).build()

    output = h_diskcache.evict_all_except_driver(dr)

    assert output["eviction_counter"] == 1
    assert hook.cache[h_diskcache.DiskCacheAdapter.nodes_history_key] == dict(A=[node_a_hash])


def test_node_source_is_hashed_once_across_executions(
    hook: h_diskcache.DiskCacheAdapter, node_a: node.Node
):
    """The adapter reuses the source hash of a node function instead of re-hashing it on
    every execution."""
    hook.cache_vars = [node_a.name]
    with mock.patch.object(
        graph_types, "hash_source_code", wraps=graph_types.hash_source_code
    ) as hash_source_code:
        for _ in range(3):
            hook.run_to_execute_node(
                node_name=node_a.name,
                node_kwargs=dict(external_input=7),
                node_callable=node_a.callable,
            )
    assert hash_source_code.call_count == 1


def test_evict_all_except_keeps_results_of_node_run_with_several_inputs(
    hook: h_diskcache.DiskCacheAdapter,
    node_a: node.Node,
    node_a_body: node.Node,
):
    """A node run with two different inputs appears twice in its history; its results must stay"""
    node_a_hash = graph_types.hash_source_code(node_a.callable, strip=True)
    node_a_body_hash = graph_types.hash_source_code(node_a_body.callable, strip=True)
    hook.cache[h_diskcache.DiskCacheAdapter.nodes_history_key] = dict(
        A=[node_a_hash, node_a_hash, node_a_body_hash]
    )
    hook.cache.set(key=("A", node_a_hash, 1), value=1, tag=f"A:{node_a_hash}")
    hook.cache.set(key=("A", node_a_hash, 2), value=2, tag=f"A:{node_a_hash}")
    hook.cache.set(key=("A", node_a_body_hash, 1), value=1, tag=f"A:{node_a_body_hash}")

    eviction_counter = h_diskcache.evict_all_except(nodes_to_keep=dict(A=node_a), cache=hook.cache)

    assert eviction_counter == 1
    assert hook.cache.get(("A", node_a_hash, 1)) == 1
    assert hook.cache.get(("A", node_a_hash, 2)) == 2
    assert hook.cache.get(("A", node_a_body_hash, 1)) is None
    assert hook.cache[h_diskcache.DiskCacheAdapter.nodes_history_key] == dict(A=[node_a_hash])


def test_evict_all_except_removes_results_with_former_key(
    hook: h_diskcache.DiskCacheAdapter, node_a: node.Node
):
    """Results stored before the key had the node name are never read again"""
    node_hash = graph_types.hash_source_code(node_a.callable, strip=True)
    hook.cache[h_diskcache.DiskCacheAdapter.nodes_history_key] = dict(A=[node_hash, node_hash])
    hook.cache.set(key=(node_hash, 1), value=1, tag=f"A.{node_hash}")
    hook.cache.set(key=("A", node_hash, ("external_input", 1)), value=1, tag=f"A:{node_hash}")

    counts = [h_diskcache.evict_all_except(dict(A=node_a), hook.cache) for _ in range(2)]

    assert counts == [1, 0]
    assert hook.cache.get((node_hash, 1)) is None
    assert hook.cache.get(("A", node_hash, ("external_input", 1))) == 1


def test_evict_all_except_when_current_version_was_never_run(
    hook: h_diskcache.DiskCacheAdapter,
    node_a: node.Node,
    node_a_body: node.Node,
):
    """Only an older version of the node is in the cache, e.g. right after editing it"""
    node_a_body_hash = graph_types.hash_source_code(node_a_body.callable, strip=True)
    hook.cache[h_diskcache.DiskCacheAdapter.nodes_history_key] = dict(A=[node_a_body_hash])

    eviction_counter = h_diskcache.evict_all_except(nodes_to_keep=dict(A=node_a), cache=hook.cache)

    assert eviction_counter == 1
    assert hook.cache[h_diskcache.DiskCacheAdapter.nodes_history_key] == dict()


def test_evict_all_except_on_fresh_cache(hook: h_diskcache.DiskCacheAdapter, node_a: node.Node):
    eviction_counter = h_diskcache.evict_all_except(nodes_to_keep=dict(A=node_a), cache=hook.cache)

    assert eviction_counter == 0
    assert hook.cache[h_diskcache.DiskCacheAdapter.nodes_history_key] == dict()


def test_eviction_keeps_running_version_after_source_edit(hook: h_diskcache.DiskCacheAdapter):
    """Editing a file without reloading it should not evict the running function's results."""
    module = ad_hoc_utils.create_module("def a(x: int) -> int:\n    return x + 1\n")
    dr = driver.Builder().with_modules(module).with_adapters(hook).build()
    assert dr.execute(["a"], inputs={"x": 1}) == {"a": 2}
    running_hash = hook.used_nodes_hash["a"]

    pathlib.Path(module.__file__).write_text("def a(x: int) -> int:\n    return x + 100\n")
    assert dr.execute(["a"], inputs={"x": 1}) == {"a": 2}
    assert dr.execute(["a"], inputs={"x": 2}) == {"a": 3}

    h_diskcache.evict_all_except_driver(dr)

    assert hook.cache.get(("a", running_hash, ("x", 1))) == 2
    assert hook.cache.get(("a", running_hash, ("x", 2))) == 3
    assert hook.cache[h_diskcache.DiskCacheAdapter.nodes_history_key] == {"a": [running_hash]}


DECORATED_NODES = {
    "extract_fields": """
@extract_fields({"a": int, "b": int})
def values(x: int) -> dict:
    return {"a": x, "b": x + 1}
""",
    "extract_columns": """
@extract_columns("a", "b")
def values(x: int) -> pd.DataFrame:
    return pd.DataFrame({"a": [x], "b": [x + 1]})
""",
    "unpack_fields": """
@unpack_fields("a", "b")
def values(x: int) -> tuple[int, int]:
    return x, x + 1
""",
    "parameterize": """
@parameterize(a={"offset": value(0)}, b={"offset": value(1)})
def values(x: int, offset: int) -> int:
    return x + offset
""",
}


@pytest.mark.parametrize("source", DECORATED_NODES.values(), ids=DECORATED_NODES.keys())
def test_decorated_nodes_keep_their_own_results(tmp_path: pathlib.Path, source: str):
    """Nodes that share a wrapper function and inputs must not share cached results, and
    editing the decorated function must not return results of the previous version."""

    def execute(source: str) -> list[int]:
        module = ad_hoc_utils.create_module(
            "import pandas as pd\nfrom hamilton.function_modifiers import *\n" + source
        )
        adapter = h_diskcache.DiskCacheAdapter(cache_path=str(tmp_path / "cache"))
        dr = driver.Builder().with_modules(module).with_adapters(adapter).build()
        results = dr.execute(["a", "b"], inputs={"x": 1})
        return [np.ravel(results[name]).item() for name in ("a", "b")]

    assert execute(source) == [1, 2]
    assert execute(source) == [1, 2]  # from cache
    assert execute(source.replace("return", "x = x * 10\n    return")) == [10, 11]


def test_parallelizable_node(tmp_path: pathlib.Path):
    """The executor wraps the callable of a `Parallelizable` node in a `functools.partial`"""
    module = ad_hoc_utils.create_module(
        """
from hamilton.htypes import Collect, Parallelizable

def item(x: int) -> Parallelizable[int]:
    yield from range(x)

def doubled(item: int) -> int:
    return item * 2

def total(doubled: Collect[int]) -> int:
    return sum(doubled)
"""
    )
    for _ in range(3):
        adapter = h_diskcache.DiskCacheAdapter(cache_path=str(tmp_path))
        dr = (
            driver.Builder()
            .with_modules(module)
            .enable_dynamic_execution(allow_experimental_mode=True)
            .with_adapters(adapter)
            .build()
        )
        # the executor only wraps the callable during the execution
        assert h_diskcache.evict_all_except_driver(dr)["eviction_counter"] == 0
        assert dr.execute(["total"], inputs={"x": 3}) == {"total": 6}


def test_evict_all_except_driver_keeps_decorated_nodes(hook: h_diskcache.DiskCacheAdapter):
    """Decorators replace the callable, but the current version must still be recognized"""
    module = ad_hoc_utils.create_module(
        "from hamilton.function_modifiers import *\n" + DECORATED_NODES["parameterize"]
    )
    dr = driver.Builder().with_modules(module).with_adapters(hook).build()
    dr.execute(["a", "b"], inputs={"x": 1})

    assert h_diskcache.evict_all_except_driver(dr)["eviction_counter"] == 0


@pytest.mark.parametrize("binding", ["value([OFFSET])", "group(value(OFFSET))"])
def test_changed_bound_value_is_not_read_from_cache(tmp_path: pathlib.Path, binding: str):
    """The source of the function stays the same when only a value passed to `@parameterize` changes"""

    def execute(offset: int) -> int:
        module = ad_hoc_utils.create_module(
            f"from hamilton.function_modifiers import *\nOFFSET = {offset}\n"
            f"@parameterize(a={{'offset': {binding}}})\n"
            "def values(x: int, offset: list[int]) -> int:\n    return x + sum(offset)\n"
        )
        adapter = h_diskcache.DiskCacheAdapter(cache_path=str(tmp_path / "cache"))
        dr = driver.Builder().with_modules(module).with_adapters(adapter).build()
        return dr.execute(["a"], inputs={"x": 1})["a"]

    assert [execute(1), execute(2), execute(2)] == [2, 3, 3]


def test_bound_values_are_hashed_once_per_execution(
    hook: h_diskcache.DiskCacheAdapter, node_a: node.Node
):
    """Bound values can be large, so they aren't hashed again for every item of a parallel block"""
    node_callable = functools.partial(node_a.callable)
    hook.cache_vars = [node_a.name]
    with mock.patch.object(default, "hash_node_version", return_value="version") as hash_version:
        for execution in (1, 2):
            hook.run_before_graph_execution(graph=graph_types.HamiltonGraph([]))
            hook.nodes_version = {node_a.name: "source_hash"}
            for item in range(3):
                hook.run_to_execute_node(
                    node_name=node_a.name,
                    node_kwargs=dict(external_input=item),
                    node_callable=node_callable,
                )
            assert hash_version.call_count == execution
            hook.run_after_graph_execution()  # closes the cache


def test_optional_inputs_with_the_same_value_have_their_own_results(tmp_path: pathlib.Path):
    module = ad_hoc_utils.create_module(
        "def a(x: int, p: int = 1, q: int = 2) -> int:\n    return x + 10 * p + 100 * q\n"
    )

    def execute(**inputs: int) -> int:
        adapter = h_diskcache.DiskCacheAdapter(cache_path=str(tmp_path / "cache"))
        dr = driver.Builder().with_modules(module).with_adapters(adapter).build()
        return dr.execute(["a"], inputs={"x": 1, **inputs})["a"]

    assert [execute(p=5), execute(q=5)] == [251, 511]
