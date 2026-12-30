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

from typing import Generic, Protocol, TypeVar

import pytest

from hamilton import ad_hoc_utils, driver
from hamilton.execution import executors
from hamilton.htypes import Collect, Parallelizable
from hamilton.lifecycle import default

from tests.resources import mismatched_types


def test_noedge_input_type_checking_without_adapter():
    with pytest.raises(ValueError):
        driver.Builder().with_modules(mismatched_types).build()


def test_noedge_input_type_checking_with_adapter():
    dr = (
        driver.Builder()
        .with_modules(mismatched_types)
        .with_adapters(default.NoEdgeAndInputTypeChecking())
        .build()
    )
    actual = dr.execute(["baz"], inputs={"a": 1.02, "number": "aaasdfdsf"})
    assert actual == {"baz": "1.02 2 aaasdfdsf"}


def test_noedge_input_type_checking_with_protocol_that_is_not_runtime_checkable():
    class Reader(Protocol):
        def read(self) -> str: ...

    class FileReader:
        def read(self) -> str:
            return "data"

    def reader() -> FileReader:
        return FileReader()

    def content(reader: Reader) -> str:
        return reader.read()

    dr = (
        driver.Builder()
        .with_modules(ad_hoc_utils.create_temporary_module(reader, content))
        .with_adapters(default.NoEdgeAndInputTypeChecking())
        .build()
    )
    assert dr.execute(["content"]) == {"content": "data"}


def test_bare_generic_producer_rejected_for_unrelated_protocol_by_default():
    T = TypeVar("T")

    class Packet(Generic[T]):
        pass

    class Reader(Protocol):
        def read(self) -> str: ...

    def reader() -> Packet:
        return Packet()

    def content(reader: Reader) -> str:
        return reader.read()

    module = ad_hoc_utils.create_temporary_module(reader, content)

    with pytest.raises(ValueError, match="content is expecting reader"):
        driver.Builder().with_modules(module).build()

    dr = (
        driver.Builder()
        .with_modules(module)
        .with_adapters(default.NoEdgeAndInputTypeChecking())
        .build()
    )
    assert dr is not None


def test_class_that_inherits_from_protocol_accepted_by_default():
    class Reader(Protocol):
        def read(self) -> str: ...

    class FileReader(Reader):
        def read(self) -> str:
            return "data"

    def reader() -> FileReader:
        return FileReader()

    def content(reader: Reader) -> str:
        return reader.read()

    module = ad_hoc_utils.create_temporary_module(reader, content)
    dr = driver.Builder().with_modules(module).build()
    assert dr.execute(["content"]) == {"content": "data"}


def test_type_argument_fixed_by_subclass_is_checked_by_default():
    T_co = TypeVar("T_co", covariant=True)

    class Reader(Protocol[T_co]):
        def read(self) -> T_co: ...

    class IntReader(Reader[int]):
        def read(self) -> int:
            return 42

    def source() -> IntReader:
        return IntReader()

    def number(source: Reader[int]) -> int:
        return source.read() + 1

    def text(source: Reader[str]) -> str:
        return source.read().upper()

    module = ad_hoc_utils.create_temporary_module(source, number)
    dr = driver.Builder().with_modules(module).build()
    assert dr.execute(["number"]) == {"number": 43}

    module = ad_hoc_utils.create_temporary_module(source, text)
    with pytest.raises(ValueError, match="text is expecting source"):
        driver.Builder().with_modules(module).build()


def test_function_input_output_type_checker_handles_pep604_union_of_generics():
    def evens(n: int) -> list[int] | None:
        return [i * 2 for i in range(n)] if n else None

    def total(evens: list[int] | None) -> int:
        return sum(evens or [])

    dr = (
        driver.Builder()
        .with_modules(ad_hoc_utils.create_temporary_module(evens, total))
        .with_adapters(default.FunctionInputOutputTypeChecker())
        .build()
    )
    assert dr.execute(["total"], inputs={"n": 3}) == {"total": 6}
    assert dr.execute(["total"], inputs={"n": 0}) == {"total": 0}


def test_function_input_output_type_checker_rejects_wrong_pep604_union_result():
    def evens(n: int) -> list[int] | None:
        return ["not", "ints"]

    dr = (
        driver.Builder()
        .with_modules(ad_hoc_utils.create_temporary_module(evens))
        .with_adapters(default.FunctionInputOutputTypeChecker())
        .build()
    )
    with pytest.raises(TypeError, match="Node evens returned a result"):
        dr.execute(["evens"], inputs={"n": 3})


def _dynamic_module():
    def items() -> Parallelizable[int]:
        yield from range(3)

    def doubled(items: int) -> int:
        return items * 2

    def total(doubled: Collect[int]) -> int:
        return sum(doubled)

    return ad_hoc_utils.create_temporary_module(items, doubled, total)


def _static_module():
    def a(x: int) -> int:
        return x + 1

    def b(a: int) -> int:
        return a * 2

    return ad_hoc_utils.create_temporary_module(a, b)


def _call(adapter, name, task_id, phase):
    kwargs = dict(node_name=name, node_tags={}, node_kwargs={}, task_id=task_id)
    if phase == "before":
        adapter.run_before_node_execution(**kwargs)
    else:
        adapter.run_after_node_execution(result=1, error=None, success=True, **kwargs)


def test_println_non_dynamic_execution_prints_and_cleans_up():
    lines = []
    adapter = default.PrintLn(print_fn=lines.append)
    dr = driver.Builder().with_modules(_static_module()).with_adapters(adapter).build()
    assert dr.execute(["b"], inputs={"x": 1}) == {"b": 4}
    assert [line.split(".")[0] for line in lines if line.startswith("Executing")] == [
        "Executing node: a",
        "Executing node: b",
    ]
    assert sum(line.startswith("Finished") for line in lines) == 2
    assert adapter.timer_dict == {}


def test_println_keeps_timers_for_the_same_node_in_different_tasks_separate():
    adapter = default.PrintLn(print_fn=lambda _: None)
    _call(adapter, "doubled", "expand-items.0", "before")
    _call(adapter, "doubled", "expand-items.1", "before")
    assert set(adapter.timer_dict) == {"expand-items.0:doubled", "expand-items.1:doubled"}
    _call(adapter, "doubled", "expand-items.0", "after")
    assert set(adapter.timer_dict) == {"expand-items.1:doubled"}
    _call(adapter, "doubled", "expand-items.1", "after")
    assert adapter.timer_dict == {}


def test_println_does_not_hide_a_missing_timer():
    adapter = default.PrintLn(print_fn=lambda _: None)
    with pytest.raises(KeyError):
        _call(adapter, "doubled", "expand-items.0", "after")


def test_println_node_filter_skips_timers_with_task_ids():
    lines = []
    adapter = default.PrintLn(
        print_fn=lines.append, node_filter=lambda node_name, node_tags: node_name == "doubled"
    )
    _call(adapter, "items", "expand-items", "before")
    _call(adapter, "items", "expand-items", "after")
    assert lines == [] and adapter.timer_dict == {}
    _call(adapter, "doubled", "expand-items.0", "before")
    _call(adapter, "doubled", "expand-items.0", "after")
    assert len(lines) == 2 and adapter.timer_dict == {}


@pytest.mark.parametrize(
    "remote_executor",
    [executors.SynchronousLocalTaskExecutor, lambda: executors.MultiThreadingExecutor(2)],
    ids=["synchronous", "multithreading"],
)
def test_println_with_dynamic_execution(remote_executor):
    lines = []
    adapter = default.PrintLn(print_fn=lines.append)
    dr = (
        driver.Builder()
        .with_modules(_dynamic_module())
        .enable_dynamic_execution(allow_experimental_mode=True)
        .with_local_executor(executors.SynchronousLocalTaskExecutor())
        .with_remote_executor(remote_executor())
        .with_adapters(adapter)
        .build()
    )
    assert dr.execute(["total"]) == {"total": 6}
    started = [line for line in lines if line.startswith("Executing node:")]
    finished = [line for line in lines if line.startswith("Finished")]
    assert len(started) == len(finished) > 3
    assert any(":doubled" in line for line in started)
    assert adapter.timer_dict == {}
