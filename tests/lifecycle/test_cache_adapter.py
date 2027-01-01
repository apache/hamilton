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
import os
import pathlib
import shelve
import subprocess
import sys
import threading
from unittest import mock

import numpy as np
import pytest

from hamilton import ad_hoc_utils, driver, graph_types, node
from hamilton.lifecycle import default
from hamilton.lifecycle.default import CacheAdapter, hash_node_version


def _callable_to_node(callable, name=None) -> node.Node:
    return node.Node.from_fn(callable, name)


@pytest.fixture()
def hook(tmp_path: pathlib.Path):
    return CacheAdapter(cache_path=str((tmp_path / "cache.db").resolve()))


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


@pytest.fixture()
def node_a_partial():
    """The function A() is a partial"""

    def A(external_input: int, remainder: int) -> int:
        return external_input % remainder

    base_node: node.Node = _callable_to_node(A)

    A = functools.partial(A, remainder=7)
    base_node._callable = A
    del base_node.input_types["remainder"]
    return base_node


@pytest.fixture()
def node_a_nested_partial():
    """The function A() is a partial"""

    def A(external_input: int, remainder: int, extra: int) -> int:
        return external_input % remainder

    base_node: node.Node = _callable_to_node(A)
    A = functools.partial(A, remainder=7)
    A = functools.partial(A, extra=7)
    base_node._callable = A
    del base_node.input_types["remainder"]
    del base_node.input_types["extra"]
    return base_node


def test_set_result(hook: CacheAdapter, node_a: node.Node):
    """Hook sets value and assert value in cache"""
    node_hash = graph_types.hash_source_code(node_a.callable, strip=True)
    node_kwargs = dict(external_input=7)
    cache_key = CacheAdapter.create_key(f"{node_a.name}.{node_hash}", node_kwargs)
    result = 2

    hook.run_before_graph_execution(graph=graph_types.HamiltonGraph([]))  # needed to open cache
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


def test_get_result(hook: CacheAdapter, node_a: node.Node):
    """Hooks get value and assert cache hit"""
    node_hash = graph_types.hash_source_code(node_a.callable, strip=True)
    node_kwargs = dict(external_input=7)
    result = 2
    cache_key = CacheAdapter.create_key(f"{node_a.name}.{node_hash}", node_kwargs)

    hook.run_before_graph_execution(graph=graph_types.HamiltonGraph([]))  # needed to open cache
    hook.cache_vars = [node_a.name]
    # run_after_node_execution() would set cache
    hook.cache[cache_key] = result
    retrieved = hook.run_to_execute_node(
        node_name=node_a.name,
        node_kwargs=node_kwargs,
        node_callable=node_a.callable,
    )

    assert retrieved == result


def test_append_nodes_history(
    hook: CacheAdapter,
    node_a: node.Node,
    node_a_body: node.Node,
):
    """Assert the CacheHook.nodes_history is growing;
    doesn't check for commit to cache
    """
    node_name = "A"
    node_kwargs = dict(external_input=7)
    hook.cache_vars = [node_a.name]

    hook.run_before_graph_execution(graph=graph_types.HamiltonGraph([]))  # needed to open cache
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


def test_commit_nodes_history(hook: CacheAdapter):
    """Commit node history to cache"""
    hook.nodes_history = dict(A=["hash_1", "hash_2"])

    hook.run_before_graph_execution(graph=graph_types.HamiltonGraph([]))  # needed to open cache
    hook.run_after_graph_execution()

    # need to reopen the hook cache
    with shelve.open(hook.cache_path) as cache:
        assert cache.get(CacheAdapter.nodes_history_key) == hook.nodes_history


def test_partial_handling(hook: CacheAdapter, node_a_partial: node.Node):
    """Tests partial functions are handled properly"""
    hook.cache_vars = [node_a_partial.name]
    hook.run_before_graph_execution(graph=graph_types.HamiltonGraph([]))  # needed to open cache
    node_kwargs = dict(external_input=7)
    result = hook.run_to_execute_node(
        node_name=node_a_partial.name,
        node_kwargs=node_kwargs,
        node_callable=node_a_partial.callable,
    )
    hook.run_after_node_execution(
        node_name=node_a_partial.name,
        node_kwargs=node_kwargs,
        result=result,
    )
    result2 = hook.run_to_execute_node(
        node_name=node_a_partial.name,
        node_kwargs=node_kwargs,
        node_callable=node_a_partial.callable,
    )
    assert result2 == result


def test_nested_partial_handling(hook: CacheAdapter, node_a_nested_partial: node.Node):
    """Tests nested partial functions are handled properly"""
    hook.cache_vars = [node_a_nested_partial.name]
    hook.run_before_graph_execution(graph=graph_types.HamiltonGraph([]))  # needed to open cache
    node_kwargs = dict(external_input=7)
    result = hook.run_to_execute_node(
        node_name=node_a_nested_partial.name,
        node_kwargs=node_kwargs,
        node_callable=node_a_nested_partial.callable,
    )
    hook.run_after_node_execution(
        node_name=node_a_nested_partial.name,
        node_kwargs=node_kwargs,
        result=result,
    )
    result2 = hook.run_to_execute_node(
        node_name=node_a_nested_partial.name,
        node_kwargs=node_kwargs,
        node_callable=node_a_nested_partial.callable,
    )
    assert result2 == result


def test_node_source_is_hashed_once_across_executions(hook: CacheAdapter, node_a: node.Node):
    """The adapter reuses the source hash of a node function instead of re-hashing it on
    every execution."""
    hook.cache_vars = [node_a.name]
    hook.run_before_graph_execution(graph=graph_types.HamiltonGraph([]))  # needed to open cache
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
        adapter = CacheAdapter(cache_path=str(tmp_path / "cache"))
        dr = driver.Builder().with_modules(module).with_adapters(adapter).build()
        results = dr.execute(["a", "b"], inputs={"x": 1})
        return [np.ravel(results[name]).item() for name in ("a", "b")]

    assert execute(source) == [1, 2]
    assert execute(source) == [1, 2]  # from cache
    assert execute(source.replace("return", "x = x * 10\n    return")) == [10, 11]


@pytest.mark.parametrize("binding", ["value([OFFSET])", "group(value(OFFSET))"])
def test_changed_bound_value_is_not_read_from_cache(tmp_path: pathlib.Path, binding: str):
    """The source of the function stays the same when only a value passed to `@parameterize` changes"""

    def execute(offset: int) -> int:
        module = ad_hoc_utils.create_module(
            f"from hamilton.function_modifiers import *\nOFFSET = {offset}\n"
            f"@parameterize(a={{'offset': {binding}}})\n"
            "def values(x: int, offset: list[int]) -> int:\n    return x + sum(offset)\n"
        )
        adapter = CacheAdapter(cache_path=str(tmp_path / "cache"))
        dr = driver.Builder().with_modules(module).with_adapters(adapter).build()
        return dr.execute(["a"], inputs={"x": 1})["a"]

    assert [execute(1), execute(2), execute(2)] == [2, 3, 3]


def test_hash_node_version_with_bound_values():
    def fn(x, y):
        return x + y

    assert hash_node_version("hash", fn) == "hash"
    # a wrapped function is not a bound value, but values bound to it are
    assert hash_node_version("hash", functools.partial(fn, _callable=fn)) == "hash"
    nested = [functools.partial(fn, _callable=functools.partial(fn, y=y)) for y in (1, 1, 2)]
    versions = [hash_node_version("hash", node_callable) for node_callable in nested]
    assert versions[0] == versions[1] != versions[2]
    # values that cannot be pickled don't raise
    assert hash_node_version("hash", functools.partial(fn, y=threading.Lock())) != "hash"


def test_bound_values_are_hashed_once_per_execution(hook: CacheAdapter, node_a: node.Node):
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


def test_hash_node_version_does_not_depend_on_set_order():
    def wrapper(*, groups=None):
        return groups

    # both sets are equal, but colliding hashes keep their insertion order
    first, second = {0, 8}, {8, 0}
    assert list(first) != list(second)
    versions = {
        hash_node_version("hash", functools.partial(wrapper, groups=[{"key": columns}]))
        for columns in (first, second)
    }
    assert len(versions) == 1


def test_hash_node_version_is_the_same_in_every_process():
    """The order of a set of strings depends on `PYTHONHASHSEED`"""
    script = """
import functools
from hamilton.lifecycle.default import hash_node_version

NAMES = {str(i) for i in range(30)}

class WithDict:
    def __init__(self, names):
        self.names = names
        self.itself = self

class WithSlots:
    __slots__ = ("nested",)
    def __init__(self, names):
        self.nested = [WithDict(names)]

class SetSubclass(set):
    pass

def wrapper(value):
    return value

for make in (WithDict, WithSlots, SetSubclass, lambda names: {frozenset(names), "a"}):
    for names in (NAMES, NAMES | {"other"}):
        print(hash_node_version("hash", functools.partial(wrapper, value=make(names))))
"""
    outputs = [
        subprocess.run(
            [sys.executable, "-c", script],
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        for seed in ("1", "777")
    ]
    assert outputs[0] == outputs[1]
    assert len(set(outputs[0])) == 8  # a changed set is still noticed


def test_optional_inputs_with_the_same_value_have_their_own_results(tmp_path: pathlib.Path):
    module = ad_hoc_utils.create_module(
        "def a(x: int, p: int = 1, q: int = 2) -> int:\n    return x + 10 * p + 100 * q\n"
    )

    def execute(**inputs: int) -> int:
        adapter = CacheAdapter(cache_path=str(tmp_path / "cache"))
        dr = driver.Builder().with_modules(module).with_adapters(adapter).build()
        return dr.execute(["a"], inputs={"x": 1, **inputs})["a"]

    assert [execute(p=5), execute(q=5)] == [251, 511]
