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

import enum
import itertools
from pathlib import Path

import pandas as pd
import pytest

from hamilton import ad_hoc_utils, driver
from hamilton.caching.adapter import CachingEventType, HamiltonCacheAdapter
from hamilton.caching.stores.file import FileResultStore
from hamilton.caching.stores.memory import InMemoryMetadataStore, InMemoryResultStore
from hamilton.caching.stores.sqlite import SQLiteMetadataStore
from hamilton.execution.executors import (
    MultiProcessingExecutor,
    MultiThreadingExecutor,
    SynchronousLocalTaskExecutor,
)
from hamilton.function_modifiers import cache as cache_decorator
from hamilton.function_modifiers import datasaver, pipe_output, source, step
from hamilton.htypes import Collect, Parallelizable

# `metadata_store` and `result_store` are imported but not directly used because they
# are pytest fixtures automatically provided to tests
from .metadata_store.test_base import metadata_store  # noqa: F401
from .result_store.test_base import result_store  # noqa: F401
from tests.resources.dynamic_parallelism import parallel_linear_basic, parallelism_with_caching


def test_restored_result_store_recomputes_missing_results(tmp_path):
    calls = []

    def answer() -> int:
        calls.append(1)
        return 42

    module = ad_hoc_utils.create_temporary_module(answer)
    metadata = InMemoryMetadataStore()
    disk = FileResultStore(tmp_path)
    first = (
        driver.Builder()
        .with_modules(module)
        .with_cache(metadata_store=metadata, result_store=disk)
        .build()
    )
    assert first.execute(["answer"]) == {"answer": 42}
    disk.delete_all()

    restored = InMemoryResultStore.load_from(disk, metadata_store=metadata)
    second = (
        driver.Builder()
        .with_modules(module)
        .with_cache(metadata_store=metadata, result_store=restored)
        .build()
    )
    assert second.execute(["answer"]) == {"answer": 42}
    assert len(calls) == 2
    assert second.execute(["answer"]) == {"answer": 42}
    assert len(calls) == 2


def _instantiate_executor(executor_cls):
    if executor_cls == SynchronousLocalTaskExecutor:
        return SynchronousLocalTaskExecutor()
    elif executor_cls == MultiProcessingExecutor:
        return MultiProcessingExecutor(max_tasks=10)
    elif executor_cls == MultiThreadingExecutor:
        return MultiThreadingExecutor(max_tasks=10)
    else:
        raise ValueError(f"Class `{executor_cls}` isn't defined in `_instantiate_executor()`")


@pytest.fixture
def executor(request):
    executor_cls = request.param
    return _instantiate_executor(executor_cls)


@pytest.fixture
def dr(request, tmp_path):
    module = request.param
    return driver.Builder().with_modules(module).with_cache(path=tmp_path).build()


def execute_dataflow(
    module,
    cache,
    final_vars: list,
    config: dict = None,
    inputs: dict = None,
    overrides: dict = None,
) -> dict:
    config = config or {}
    inputs = inputs or {}
    overrides = overrides or {}

    dr = driver.Builder().with_modules(module).with_adapters(cache).with_config(config).build()
    results = dr.execute(final_vars, inputs=inputs, overrides=overrides)
    return results


def check_execution(cache, did: list[str] = None, did_not: list[str] = None):
    did = did if did is not None else []
    did_not = did_not if did_not is not None else []

    latest_logs = cache.logs(cache.last_run_id, level="debug")
    for did_name in did:
        assert any(e.event_type == CachingEventType.EXECUTE_NODE for e in latest_logs[did_name])

    for did_not_name in did_not:
        assert not any(
            e.event_type == CachingEventType.EXECUTE_NODE for e in latest_logs[did_not_name]
        )


def check_execution_task_based(cache, did: list[str] = None, did_not: list[str] = None):
    did = did if did is not None else []
    did_not = did_not if did_not is not None else []

    latest_logs = cache.logs(cache.last_run_id, level="debug")
    for key in latest_logs:
        if not isinstance(key, tuple):
            # keys that aren't (node_name, task_id) tuples are from the `code_version` event
            continue

        node_name, task_id = key
        if node_name in did:
            assert any(e.event_type == CachingEventType.EXECUTE_NODE for e in latest_logs[key])
        elif node_name in did_not:
            assert not any(e.event_type == CachingEventType.EXECUTE_NODE for e in latest_logs[key])


def check_metadata_store_size(cache, size: int):
    assert cache.metadata_store.size == size


def check_results_exist_in_store(cache, expected_nodes):
    run_metadata = cache.metadata_store.get_run(cache.last_run_id)

    for entry in run_metadata:
        data_version = entry["data_version"]
        if isinstance(data_version, dict):
            for item_data_version in data_version.values():
                assert cache.result_store.exists(item_data_version)
        else:
            assert cache.result_store.exists(data_version)


def node_A():
    def A() -> int:
        return 1

    return A


def node_A_code_change_same_result():
    def A() -> int:
        return 1 + 0

    return A


def node_A_code_change_different_result():
    def A() -> int:
        return 2

    return A


def node_B_depends_on_A():
    def B(A: int) -> int:
        return 0 - A

    return B


def node_B_raises():
    def B(A: int) -> int:
        raise ValueError()

    return B


def node_C_depends_on_B():
    def C(B: int) -> int:
        return B + 1

    return C


def test_code_change_same_result_do_recompute(tmp_path):
    cache = HamiltonCacheAdapter(path=tmp_path)
    module_1 = ad_hoc_utils.create_temporary_module(node_A())
    module_2 = ad_hoc_utils.create_temporary_module(node_A_code_change_same_result())
    final_vars = ["A"]

    # execution 1: populate cache
    results_1 = execute_dataflow(module=module_1, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A"])
    check_metadata_store_size(cache=cache, size=1)
    check_results_exist_in_store(cache, ["A"])

    # execution 2: retrieve under the same condition
    results_2 = execute_dataflow(module=module_1, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did_not=["A"])
    check_metadata_store_size(cache=cache, size=1)
    check_results_exist_in_store(cache, ["A"])
    assert results_2 == results_1

    # execution 3: execute after code change.
    execute_dataflow(module=module_2, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A"])


def test_code_change_different_result_do_recompute(tmp_path):
    cache = HamiltonCacheAdapter(path=tmp_path)
    module_1 = ad_hoc_utils.create_temporary_module(node_A())
    module_2 = ad_hoc_utils.create_temporary_module(node_A_code_change_different_result())
    final_vars = ["A"]

    # execution 1: populate cache
    results_1 = execute_dataflow(module=module_1, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A"])
    check_metadata_store_size(cache=cache, size=1)
    check_results_exist_in_store(cache, ["A"])

    # execution 2: retrieve under the same condition
    results_2 = execute_dataflow(module=module_1, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did_not=["A"])
    check_metadata_store_size(cache=cache, size=1)
    check_results_exist_in_store(cache, ["A"])
    assert results_2 == results_1

    # execution 3: execute after code change.
    execute_dataflow(module=module_2, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A"])


def test_input_data_change_do_recompute(tmp_path):
    cache = HamiltonCacheAdapter(path=tmp_path)
    module = ad_hoc_utils.create_temporary_module(node_B_depends_on_A())
    final_vars = ["B"]
    inputs1 = {"A": 1}
    inputs2 = {"A": 2}

    # execution 1: populate cache
    results_1 = execute_dataflow(module=module, cache=cache, final_vars=final_vars, inputs=inputs1)
    check_execution(cache=cache, did=["B"])
    check_metadata_store_size(cache=cache, size=1)
    check_results_exist_in_store(cache, ["B"])

    # execution 2: retrieve under the same condition
    results_2 = execute_dataflow(module=module, cache=cache, final_vars=final_vars, inputs=inputs1)
    check_execution(cache=cache, did_not=["B"])
    check_metadata_store_size(cache=cache, size=1)
    check_results_exist_in_store(cache, ["B"])
    assert results_2 == results_1

    # execution 3: execute with input data change
    execute_dataflow(module=module, cache=cache, final_vars=final_vars, inputs=inputs2)
    check_execution(cache=cache, did=["B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["B"])


def test_dependency_code_change_same_result_dont_recompute(tmp_path):
    cache = HamiltonCacheAdapter(path=tmp_path)
    module_1 = ad_hoc_utils.create_temporary_module(node_A(), node_B_depends_on_A())
    module_2 = ad_hoc_utils.create_temporary_module(
        node_A_code_change_same_result(), node_B_depends_on_A()
    )
    final_vars = ["B"]

    # execution 1: populate cache
    results_1 = execute_dataflow(module=module_1, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A", "B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A", "B"])

    # execution 2: retrieve under the same condition
    results_2 = execute_dataflow(module=module_1, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did_not=["A", "B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A", "B"])
    assert results_2 == results_1

    # execution 3: execute with dependency code change
    execute_dataflow(module=module_2, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A"], did_not=["B"])
    check_metadata_store_size(cache=cache, size=3)
    check_results_exist_in_store(cache, ["A", "B"])


def test_dependency_code_change_different_result_do_recompute(tmp_path):
    cache = HamiltonCacheAdapter(path=tmp_path)
    module_1 = ad_hoc_utils.create_temporary_module(node_A(), node_B_depends_on_A())
    module_2 = ad_hoc_utils.create_temporary_module(
        node_A_code_change_different_result(), node_B_depends_on_A()
    )
    final_vars = ["B"]

    # execution 1: populate cache
    results_1 = execute_dataflow(module=module_1, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A", "B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A", "B"])

    # execution 2: retrieve under the same condition
    results_2 = execute_dataflow(module=module_1, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did_not=["A", "B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A", "B"])
    assert results_2 == results_1

    # execution 3: execute with dependency code change
    execute_dataflow(module=module_2, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A", "B"])
    check_metadata_store_size(cache=cache, size=4)
    check_results_exist_in_store(cache, ["A", "B"])


def test_override_with_same_value_dont_recompute(tmp_path):
    cache = HamiltonCacheAdapter(path=tmp_path)
    module = ad_hoc_utils.create_temporary_module(node_A(), node_B_depends_on_A())
    overrides = {"A": 1}
    final_vars = ["B"]

    # execution 1: populate cache
    results_1 = execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A", "B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A", "B"])

    # execution 2: retrieve under the same condition
    results_2 = execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did_not=["A", "B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A", "B"])
    assert results_2 == results_1

    # execution 3: execute with override
    execute_dataflow(module=module, cache=cache, final_vars=final_vars, overrides=overrides)
    check_execution(cache=cache, did_not=["A", "B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A", "B"])


def test_override_with_different_value_do_recompute(tmp_path):
    cache = HamiltonCacheAdapter(path=tmp_path)
    module = ad_hoc_utils.create_temporary_module(node_A(), node_B_depends_on_A())
    overrides = {"A": 13}
    final_vars = ["B"]

    # execution 1: populate cache
    results_1 = execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A", "B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A", "B"])

    # execution 2: retrieve under the same condition
    results_2 = execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did_not=["A", "B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A", "B"])
    assert results_2 == results_1

    # execution 3: execute with override
    execute_dataflow(module=module, cache=cache, final_vars=final_vars, overrides=overrides)
    check_execution(cache=cache, did=["B"], did_not=["A"])
    check_metadata_store_size(cache=cache, size=3)
    check_results_exist_in_store(cache, ["B"])  # overrides are not stored


def test_node_that_raises_error(tmp_path):
    cache = HamiltonCacheAdapter(path=tmp_path)
    module_1 = ad_hoc_utils.create_temporary_module(node_A(), node_B_depends_on_A())
    module_2 = ad_hoc_utils.create_temporary_module(node_A(), node_B_raises())
    final_vars = ["B"]

    # execution 1: populate cache
    results_1 = execute_dataflow(module=module_1, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A", "B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A", "B"])

    # execution 2: retrieve under the same condition
    results_2 = execute_dataflow(module=module_1, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did_not=["A", "B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A", "B"])
    assert results_2 == results_1

    # execution 3: execute with raising node
    # B doesn't count as `did execute` because it raised an Exception
    with pytest.raises(ValueError):
        execute_dataflow(module=module_2, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did_not=["A"])
    assert any(
        e.event_type == CachingEventType.FAILED_EXECUTION
        for e in cache.logs(cache.run_ids[-1], level="debug")["B"]
    )
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A"])


def test_caching_pandas_dataframe(tmp_path):
    def A() -> pd.DataFrame:
        return pd.DataFrame({"foo": [0, 1], "bar": ["a", "b"]})

    def B(A: pd.DataFrame) -> pd.DataFrame:
        A["baz"] = pd.Series([True, False])
        return A

    cache = HamiltonCacheAdapter(path=tmp_path)
    module = ad_hoc_utils.create_temporary_module(A, B)
    final_vars = ["B"]

    # execution 1: populate cache
    execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A", "B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A", "B"])

    # execution 2: retrieve under the same condition
    execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did_not=["A", "B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A", "B"])


class Unit(enum.Enum):
    METER = "m"
    FOOT = "ft"


def test_nodes_with_enum_values_are_cached(tmp_path):
    def chosen_unit(unit: Unit) -> Unit:
        return unit

    def label(chosen_unit: Unit) -> str:
        return f"[{chosen_unit.value}]"

    module = ad_hoc_utils.create_temporary_module(chosen_unit, label)

    def run(unit):
        cache = HamiltonCacheAdapter(path=tmp_path)
        results = execute_dataflow(
            module=module, cache=cache, final_vars=["label"], inputs={"unit": unit}
        )
        return cache, results["label"]

    cache, result = run(Unit.METER)
    check_execution(cache=cache, did=["chosen_unit", "label"])
    assert result == "[m]"

    cache, result = run(Unit.METER)
    check_execution(cache=cache, did_not=["chosen_unit", "label"])
    assert result == "[m]"

    cache, result = run(Unit.FOOT)
    check_execution(cache=cache, did=["chosen_unit", "label"])
    assert result == "[ft]"


class Scale(enum.Enum):
    __slots__ = ("_name_", "_value_")
    SMALL = 1
    LARGE = 2


def test_nodes_with_slotted_enum_values_get_their_own_result(tmp_path):
    def size(scale: Scale) -> int:
        return scale.value

    module = ad_hoc_utils.create_temporary_module(size)
    for scale in Scale:
        results = execute_dataflow(
            module=module,
            cache=HamiltonCacheAdapter(path=tmp_path),
            final_vars=["size"],
            inputs={"scale": scale},
        )
        assert results["size"] == scale.value


def test_recompute_behavior(tmp_path):
    cache = HamiltonCacheAdapter(path=tmp_path)
    module = ad_hoc_utils.create_temporary_module(node_A(), node_B_depends_on_A())
    final_vars = ["B"]

    # execution 1: populate cache
    results_1 = execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A", "B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A", "B"])

    # execution 2: retrieve under the same condition
    results_2 = execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did_not=["A", "B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A", "B"])
    assert results_2 == results_1

    cache._recompute = ["A"]
    # execution 3: force recompute A
    # metadata size doesn't increase because it's a duplicate entry
    execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A"], did_not=["B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A", "B"])


def test_recompute_refreshes_persistent_cache_for_later_default_runs(tmp_path):
    def source_text(source_file: str) -> str:
        return Path(source_file).read_text(encoding="utf-8")

    def rendered(source_text: str) -> str:
        return f"read:{source_text}"

    module = ad_hoc_utils.create_temporary_module(source_text, rendered)
    source_file = tmp_path / "source.txt"
    cache_path = tmp_path / "cache"
    inputs = {"source_file": str(source_file)}

    source_file.write_text("old", encoding="utf-8")
    initial = driver.Builder().with_modules(module).with_cache(path=cache_path).build()
    assert initial.execute(["rendered"], inputs=inputs) == {"rendered": "read:old"}

    source_file.write_text("fresh", encoding="utf-8")
    refreshed = (
        driver.Builder()
        .with_modules(module)
        .with_cache(path=cache_path, recompute=["source_text"])
        .build()
    )
    assert refreshed.execute(["rendered"], inputs=inputs) == {"rendered": "read:fresh"}
    check_execution(refreshed.cache, did=["source_text", "rendered"])

    source_file.write_text("uncached", encoding="utf-8")
    resumed = driver.Builder().with_modules(module).with_cache(path=cache_path).build()
    assert resumed.execute(["rendered"], inputs=inputs) == {"rendered": "read:fresh"}
    check_execution(resumed.cache, did_not=["source_text", "rendered"])


@pytest.mark.parametrize("legacy_metadata", [False, True], ids=["new_cache", "legacy_cache"])
def test_saver_cache_keeps_metadata_for_each_destination(tmp_path, legacy_metadata):
    @datasaver()
    def save_orders(destination: str) -> dict:
        path = Path(destination)
        with path.open("a", encoding="utf-8") as output:
            output.write("order-1\n")
        return {"path": destination, "writes": len(path.read_text(encoding="utf-8").splitlines())}

    module = ad_hoc_utils.create_temporary_module(save_orders)

    def build(behavior="default"):
        return (
            driver.Builder()
            .with_modules(module)
            .with_cache(path=tmp_path / "cache", default_saver_behavior=behavior)
            .build()
        )

    first = tmp_path / "first.txt"
    second = tmp_path / "second.txt"
    dr = build()

    def execute(active_driver, path):
        return active_driver.execute(["save_orders"], inputs={"destination": str(path)})[
            "save_orders"
        ]

    first_result = execute(dr, first)
    assert first_result == {"path": str(first), "writes": 1}
    assert execute(dr, second) == {"path": str(second), "writes": 1}

    if legacy_metadata:
        # Both inputs used to share the first result via the saver name.
        cache = dr.cache
        run_id = cache.last_run_id
        cache_key = cache.get_cache_key(run_id, "save_orders")
        cache.result_store.set("save_orders__metadata", first_result)
        cache.metadata_store.set(
            cache_key=cache_key,
            data_version="save_orders__metadata",
            run_id=run_id,
            node_name="save_orders",
            code_version=cache.code_versions[run_id]["save_orders"],
        )

    expected_writes = 2 if legacy_metadata else 1
    assert execute(build(), second) == {"path": str(second), "writes": expected_writes}
    hit = build()
    assert execute(hit, second) == {"path": str(second), "writes": expected_writes}
    events = hit.cache.logs(hit.cache.last_run_id, level="debug")["save_orders"]
    assert not any(event.event_type == CachingEventType.SET_RESULT for event in events)
    assert second.read_text(encoding="utf-8").splitlines() == ["order-1"] * expected_writes

    refreshed = {"path": str(second), "writes": expected_writes + 1}
    assert execute(build("recompute"), second) == refreshed
    assert execute(build(), second) == refreshed
    assert execute(build(), first) == first_result
    assert first.read_text(encoding="utf-8") == "order-1\n"


def test_recomputed_saver_preserves_history_and_reuses_stable_path(tmp_path):
    writes = []

    @datasaver()
    def save_orders() -> dict:
        writes.append("order")
        return {"path": "orders.txt", "writes": len(writes)}

    def write_count(save_orders: dict) -> int:
        return save_orders["writes"]

    def export_path(save_orders: dict) -> str:
        return save_orders["path"]

    def link(export_path: str) -> str:
        return f"download/{export_path}"

    dr = (
        driver.Builder()
        .with_modules(
            ad_hoc_utils.create_temporary_module(save_orders, write_count, export_path, link)
        )
        .with_cache(path=tmp_path, default_saver_behavior="recompute")
        .build()
    )
    assert dr.execute(["write_count", "link"]) == {"write_count": 1, "link": "download/orders.txt"}
    first_version = dr.cache.get_data_version(dr.cache.last_run_id, "save_orders")
    assert dr.execute(["write_count", "link"]) == {"write_count": 2, "link": "download/orders.txt"}
    check_execution(dr.cache, did=["save_orders", "write_count", "export_path"], did_not=["link"])
    assert dr.cache.result_store.get(first_version) == {"path": "orders.txt", "writes": 1}


def test_cached_parallel_saver_returns_each_items_metadata(tmp_path):
    saved = []

    def item() -> Parallelizable[int]:
        yield from range(3)

    @datasaver()
    def save_item(item: int) -> dict:
        saved.append(item)
        return {"id": item}

    def saved_ids(save_item: Collect[dict]) -> list:
        return sorted(metadata["id"] for metadata in save_item)

    dr = (
        driver.Builder()
        .with_modules(ad_hoc_utils.create_temporary_module(item, save_item, saved_ids))
        .enable_dynamic_execution(allow_experimental_mode=True)
        .with_remote_executor(SynchronousLocalTaskExecutor())
        # A cached collector would hide which metadata each task returned.
        .with_cache(path=tmp_path, default_saver_behavior="default", recompute=["saved_ids"])
        .build()
    )

    assert dr.execute(["saved_ids"]) == {"saved_ids": [0, 1, 2]}
    assert dr.execute(["saved_ids"]) == {"saved_ids": [0, 1, 2]}
    assert sorted(saved) == [0, 1, 2]


def test_disable_behavior(tmp_path):
    cache = HamiltonCacheAdapter(path=tmp_path)
    module = ad_hoc_utils.create_temporary_module(
        node_A(), node_B_depends_on_A(), node_C_depends_on_B()
    )
    final_vars = ["C"]

    # execution 1: populate cache
    results_1 = execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A", "B", "C"])
    check_metadata_store_size(cache=cache, size=3)
    check_results_exist_in_store(cache, ["A", "B", "C"])

    # execution 2: retrieve under the same condition
    results_2 = execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did_not=["A", "B", "C"])
    check_metadata_store_size(cache=cache, size=3)
    check_results_exist_in_store(cache, ["A", "B", "C"])
    assert results_2 == results_1

    cache._disable = ["A"]
    # execution 3: disable A means it forces reexecution of dependent nodes
    # A doesn't produce any metadata or result
    # metadata size grows for each rexecution of B
    execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A", "B"], did_not=["C"])
    check_metadata_store_size(cache=cache, size=4)
    check_results_exist_in_store(cache, ["A", "B", "C"])

    # execution 4: keeps forcing re-execution of A and B as long as A is DISABLE
    execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A", "B"], did_not=["C"])
    check_metadata_store_size(cache=cache, size=5)
    check_results_exist_in_store(cache, ["A", "B", "C"])


def test_ignore_behavior(tmp_path):
    cache = HamiltonCacheAdapter(path=tmp_path)
    module = ad_hoc_utils.create_temporary_module(node_A(), node_B_depends_on_A())
    final_vars = ["B"]

    # execution 1: populate cache
    results_1 = execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A", "B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A", "B"])

    # execution 2: retrieve under the same condition
    results_2 = execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did_not=["A", "B"])
    check_metadata_store_size(cache=cache, size=2)
    check_results_exist_in_store(cache, ["A", "B"])
    assert results_2 == results_1

    cache._ignore = ["A"]
    # execution 3: a new key that ignores A will be recomputed for B
    # A doesn't produce any metadata or result, only B adds a metadata entry for its <ignore> key
    execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A", "B"])
    check_metadata_store_size(cache=cache, size=3)
    check_results_exist_in_store(cache, ["A", "B"])

    # execution 4: B can be retrieved using its new key that ignores A
    # A executes but does not produce any metadata, so size remains 3
    execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A"], did_not=["B"])
    check_metadata_store_size(cache=cache, size=3)
    check_results_exist_in_store(cache, ["A", "B"])


def test_ignore_behavior_from_start(tmp_path):
    cache = HamiltonCacheAdapter(path=tmp_path)
    module = ad_hoc_utils.create_temporary_module(node_A(), node_B_depends_on_A())
    final_vars = ["B"]
    cache._ignore = ["A"]

    # execution 1: A executes without caching metadata or result; B executes and is cached with <ignore> key
    execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A", "B"])
    check_metadata_store_size(cache=cache, size=1)
    check_results_exist_in_store(cache, ["B"])
    assert len([p for p in cache.result_store.path.iterdir() if p.name != "metadata_store.db"]) == 1

    # execution 2: A re-executes, B hits cache; metadata store size stays 1
    execute_dataflow(module=module, cache=cache, final_vars=final_vars)
    check_execution(cache=cache, did=["A"], did_not=["B"])
    check_metadata_store_size(cache=cache, size=1)
    check_results_exist_in_store(cache, ["B"])
    assert len([p for p in cache.result_store.path.iterdir() if p.name != "metadata_store.db"]) == 1


def test_result_is_materialized_to_file(tmp_path):
    @cache_decorator(format="json")
    def foo() -> dict:
        return {"hello": "world"}

    node_name = "foo"
    module = ad_hoc_utils.create_temporary_module(foo)
    dr = driver.Builder().with_modules(module).with_cache(path=tmp_path).build()

    result = dr.execute([node_name])
    data_version = dr.cache.version_data(result[node_name])
    retrieved_result = dr.cache.result_store.get(data_version)

    assert result[node_name] == retrieved_result


EXECUTORS_AND_STORES_CONFIGURATIONS = list(
    itertools.product(
        [SynchronousLocalTaskExecutor, MultiThreadingExecutor, MultiProcessingExecutor],
        [SQLiteMetadataStore],
        [FileResultStore],
    )
)

# InMemory stores can't be used with multiprocessing because they don't share memory.
IN_MEMORY_CONFIGURATIONS = list(
    itertools.product(
        [SynchronousLocalTaskExecutor, MultiThreadingExecutor],
        [InMemoryMetadataStore, SQLiteMetadataStore],
        [InMemoryResultStore, FileResultStore],
    )
)

EXECUTORS_AND_STORES_CONFIGURATIONS += IN_MEMORY_CONFIGURATIONS


@pytest.mark.parametrize(
    ("executor", "metadata_store", "result_store"),
    EXECUTORS_AND_STORES_CONFIGURATIONS,
    indirect=True,
)
def test_parallel_synchronous_step_by_step(executor, metadata_store, result_store):  # noqa: F811
    dr = (
        driver.Builder()
        .with_modules(parallel_linear_basic)
        .with_cache(metadata_store=metadata_store, result_store=result_store)
        .enable_dynamic_execution(allow_experimental_mode=True)
        .with_remote_executor(executor)
        .build()
    )

    dr.execute(["final"])
    check_execution_task_based(
        cache=dr.cache,
        did=[
            "number_of_steps",
            "steps",
            "step_squared",
            "step_cubed",
            "step_squared_plus_step_cubed",
            "sum_step_squared_plus_step_cubed",
            "final",
        ],
    )
    check_metadata_store_size(cache=dr.cache, size=22)
    check_results_exist_in_store(
        cache=dr.cache,
        expected_nodes=[
            "number_of_steps",
            "steps",
            "step_squared",
            "step_cubed",
            "step_squared_plus_step_cubed",
            "sum_step_squared_plus_step_cubed",
            "final",
        ],
    )

    # execution 2: expand node `steps` must be recomputed because of the iterator.
    dr.execute(["final"])
    check_execution_task_based(
        cache=dr.cache,
        did=["steps"],
        did_not=[
            "number_of_steps",
            "step_squared",
            "step_cubed",
            "step_squared_plus_step_cubed",
            "sum_step_squared_plus_step_cubed",
            "final",
        ],
    )
    check_metadata_store_size(cache=dr.cache, size=22)
    check_results_exist_in_store(
        cache=dr.cache,
        expected_nodes=[
            "number_of_steps",
            "steps",
            "step_squared",
            "step_cubed",
            "step_squared_plus_step_cubed",
            "sum_step_squared_plus_step_cubed",
            "final",
        ],
    )


@pytest.mark.parametrize(
    "executor",
    [SynchronousLocalTaskExecutor, MultiProcessingExecutor, MultiThreadingExecutor],
    indirect=True,
)
def test_materialize_parallel_branches(tmp_path, executor):
    # NOTE the module can't be defined here because multithreading requires functions to be top-level.
    dr = (
        driver.Builder()
        .with_modules(parallelism_with_caching)
        .with_cache(path=tmp_path)
        .enable_dynamic_execution(allow_experimental_mode=True)
        .with_remote_executor(executor)
        .build()
    )

    # execution 1
    dr.execute(["collect_node"])
    check_execution_task_based(cache=dr.cache, did=["expand_node", "inside_branch", "collect_node"])
    check_metadata_store_size(cache=dr.cache, size=10)
    check_results_exist_in_store(
        cache=dr.cache, expected_nodes=["expand_node", "inside_branch", "collect_node"]
    )

    # execution 2: expand node must be recomputed because of the iterator.
    # values for `inside_branch` are retrieved from the JSON materialization
    dr.execute(["collect_node"])
    check_execution_task_based(
        cache=dr.cache, did=["expand_node"], did_not=["inside_branch", "collect_node"]
    )
    check_metadata_store_size(cache=dr.cache, size=10)
    check_results_exist_in_store(
        cache=dr.cache, expected_nodes=["expand_node", "inside_branch", "collect_node"]
    )


class _UnserializableRefresh:
    def __reduce__(self):
        raise TypeError("refresh persistence failed")


@pytest.mark.parametrize("failure", ["store", "serialization"])
def test_failed_refresh_preserves_previous_mapping(tmp_path, failure):
    class FailingResultStore(FileResultStore):
        fail = False

        def set(self, *args, **kwargs):
            if self.fail:
                raise OSError("refresh persistence failed")
            return super().set(*args, **kwargs)

    state = [1]

    def changing() -> object:
        return state[0]

    module = ad_hoc_utils.create_temporary_module(changing)
    metadata = SQLiteMetadataStore(tmp_path / "metadata")
    results = FailingResultStore(tmp_path / "results")
    first = (
        driver.Builder()
        .with_modules(module)
        .with_cache(metadata_store=metadata, result_store=results)
        .build()
    )
    assert first.execute(["changing"]) == {"changing": 1}
    key = first.cache.get_cache_key(first.cache.last_run_id, "changing")
    original_version = metadata.get(key)
    state[0] = 2 if failure == "store" else _UnserializableRefresh()
    results.fail = failure == "store"
    refresh = (
        driver.Builder()
        .with_modules(module)
        .with_cache(metadata_store=metadata, result_store=results, recompute=["changing"])
        .build()
    )
    with pytest.raises(Exception, match="refresh persistence failed"):
        refresh.execute(["changing"])
    assert metadata.get(key) == original_version
    assert metadata.get_run(refresh.cache.last_run_id) == []
    assert results.get(original_version) == 1
    results.fail = False
    default = (
        driver.Builder()
        .with_modules(module)
        .with_cache(metadata_store=metadata, result_store=results)
        .build()
    )
    assert default.execute(["changing"]) == {"changing": 1}


def test_refresh_records_history_but_cache_hit_does_not(tmp_path):
    def constant() -> int:
        return 1

    module = ad_hoc_utils.create_temporary_module(constant)
    first = driver.Builder().with_modules(module).with_cache(path=tmp_path).build()
    first.execute(["constant"])
    hit = driver.Builder().with_modules(module).with_cache(path=tmp_path).build()
    hit.execute(["constant"])
    assert hit.cache.metadata_store.get_run(hit.cache.last_run_id) == []
    refresh = (
        driver.Builder()
        .with_modules(module)
        .with_cache(path=tmp_path, recompute=["constant"])
        .build()
    )
    refresh.execute(["constant"])
    assert len(refresh.cache.metadata_store.get_run(refresh.cache.last_run_id)) == 1


def test_consistent_cache_key_with_or_without_default_parameter(tmp_path):
    def foo(external_dep: int = 3) -> int:
        return external_dep + 1

    cache = HamiltonCacheAdapter(path=tmp_path)
    module = ad_hoc_utils.create_temporary_module(foo)
    final_vars = ["foo"]
    inputs_1 = {}
    inputs_2 = {"external_dep": 3}

    # execution 1: populate cache
    execute_dataflow(module=module, cache=cache, final_vars=final_vars, inputs=inputs_1)
    check_execution(cache=cache, did=["foo"])
    cache_key_1 = cache.cache_keys[cache.last_run_id]["foo"]

    # execution 2: retrieve under the same condition
    execute_dataflow(module=module, cache=cache, final_vars=final_vars, inputs=inputs_2)
    check_execution(cache=cache, did_not=["foo"])
    cache_key_2 = cache.cache_keys[cache.last_run_id]["foo"]

    assert cache_key_1 == cache_key_2


def _step_with_defaults(x: int, a: int = 10, b: int = 20) -> int:
    return x + 10 * a + b


@pytest.mark.parametrize(
    ("step_kwargs", "inputs", "expected"),
    [
        ({"a": source("b"), "b": source("b")}, {}, 121),
        ({"a": source("b"), "b": source("b")}, {"b": 5}, 56),
        ({"a": source("b"), "b": source("a")}, {}, 121),
        ({"a": source("c")}, {}, 121),
        ({"a": source("c")}, {"c": 5}, 71),
        ({"a": 5}, {}, 71),
    ],
    ids=["shared", "shared-given", "swapped", "renamed", "renamed-given", "literal"],
)
def test_step_uses_the_same_defaults_with_and_without_cache(
    step_kwargs, inputs, expected, tmp_path
):
    @pipe_output(step(_step_with_defaults, **step_kwargs))
    def result() -> int:
        return 1

    module = ad_hoc_utils.create_temporary_module(result)
    plain = driver.Builder().with_modules(module).build()
    cached = driver.Builder().with_modules(module).with_cache(path=tmp_path).build()

    assert plain.execute(["result"], inputs=inputs) == {"result": expected}
    assert cached.execute(["result"], inputs=inputs) == {"result": expected}
    assert cached.execute(["result"], inputs=inputs) == {"result": expected}


def test_dataframe_with_unhashable_cells_does_not_fail(tmp_path):
    def tokens() -> pd.DataFrame:
        return pd.DataFrame({"tokens": [["a", "b"], ["c"]], "n": [2, 1]})

    def total(tokens: pd.DataFrame) -> int:
        return int(tokens["n"].sum())

    cache = HamiltonCacheAdapter(path=tmp_path)
    module = ad_hoc_utils.create_temporary_module(tokens, total)

    for _ in range(2):
        results = execute_dataflow(module=module, cache=cache, final_vars=["total"])
        assert results["total"] == 3


def test_lazyframes_of_different_runs_are_not_mixed_up(tmp_path):
    """A new LazyFrame often gets the memory address of the one from the run before."""
    polars = pytest.importorskip("polars")

    def data(limit: int) -> polars.LazyFrame:
        return polars.LazyFrame({"x": range(10)}).filter(polars.col("x") >= limit)

    def rows(data: polars.LazyFrame) -> int:
        return data.collect().height

    module = ad_hoc_utils.create_temporary_module(data, rows)
    dr = driver.Builder().with_modules(module).with_cache(path=str(tmp_path)).build()

    results = [dr.execute(["rows"], inputs={"limit": limit})["rows"] for limit in range(10)]
    assert results == [10 - limit for limit in range(10)]

    # the same input still comes from the cache
    assert dr.execute(["rows"], inputs={"limit": 3}) == {"rows": 7}
    logs = dr.cache.logs(run_id=dr.cache.last_run_id, level="debug")
    events = [event.event_type for name in ("data", "rows") for event in logs[name]]
    assert CachingEventType.EXECUTE_NODE not in events


def test_unhashable_result_persists_across_drivers_and_refresh(tmp_path):
    calls = []

    def value() -> object:
        calls.append(1)
        return object()

    module = ad_hoc_utils.create_temporary_module(value)

    def build(recompute=False):
        return (
            driver.Builder()
            .with_modules(module)
            .with_cache(path=tmp_path, recompute=["value"] if recompute else [])
            .build()
        )

    first = build()
    assert type(first.execute(["value"])["value"]) is object
    key = first.cache.get_cache_key(first.cache.last_run_id, "value")
    original_version = first.cache.metadata_store.get(key)
    assert type(build().execute(["value"])["value"]) is object
    assert len(calls) == 1
    refresh = build(recompute=True)
    assert type(refresh.execute(["value"])["value"]) is object
    assert refresh.cache.metadata_store.get(key) != original_version
    assert type(build().execute(["value"])["value"]) is object
    assert len(calls) == 2
