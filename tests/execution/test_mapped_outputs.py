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

import pickle

import pytest

from hamilton import ad_hoc_utils, base, driver
from hamilton.execution.executors import SynchronousLocalTaskExecutor
from hamilton.execution.grouping import GroupByRepeatableBlocks, GroupNodesIndividually
from hamilton.function_modifiers import save_to, source
from hamilton.htypes import Collect
from hamilton.io.materialization import to
from hamilton.lifecycle.base import BasePreNodeExecute

from tests.resources.dynamic_parallelism import parallel_collect_multiple_arguments as flow
from tests.resources.dynamic_parallelism import parallel_linear_basic


def build(*modules, grouping_strategy=None, adapters=()):
    return (
        driver.Builder()
        .with_modules(*modules)
        .with_adapters(*adapters)
        .enable_dynamic_execution(allow_experimental_mode=True)
        .with_remote_executor(SynchronousLocalTaskExecutor())
        .with_grouping_strategy(grouping_strategy or GroupByRepeatableBlocks())
        .build()
    )


@pytest.fixture(autouse=True)
def reset_counter():
    flow._reset_counter()
    yield
    flow._reset_counter()


@pytest.fixture
def dr():
    def unrelated() -> str:
        return "independent"

    return build(flow, ad_hoc_utils.create_temporary_module(unrelated))


@pytest.mark.parametrize("iterations", [0, 1, 3])
@pytest.mark.parametrize("outputs", [["double"], ["summed", "double"]])
@pytest.mark.parametrize("method", ["execute", "validate_execution"])
def test_mapped_output_is_rejected_before_work(dr, iterations, outputs, method):
    with pytest.raises(ValueError) as error:
        getattr(dr, method)(outputs, inputs={"iterations": iterations})
    assert not flow._fn_call_counter
    assert "Remove 'double'" in str(error.value)
    action = "keep" if "summed" in outputs else "request"
    assert f"{action} Collect output 'summed'" in str(error.value)


@pytest.mark.parametrize(
    ("method", "selection"),
    [
        ("raw_execute", {"final_vars": ["double"]}),
        ("execute", {"final_vars": [flow.double]}),
        ("validate_execution", {"final_vars": [flow.double]}),
        ("validate_materialization", {"additional_vars": ["double"]}),
        ("materialize", {"additional_vars": ["double"]}),
    ],
)
def test_other_mapped_requests(dr, method, selection):
    with pytest.raises(ValueError, match="double") as error:
        getattr(dr, method)(**selection, inputs={"iterations": 3})
    assert "request Collect output 'summed'" in str(error.value)
    assert not flow._fn_call_counter


def test_two_mapped_outputs_including_indirect_consumer():
    calls = []

    class RecordCalls(BasePreNodeExecute):
        def pre_node_execute(self, *, run_id, node_, kwargs, task_id=None):
            calls.append(node_.name)

    dr = build(parallel_linear_basic, adapters=(RecordCalls(),))
    with pytest.raises(ValueError) as error:
        dr.execute(["final", "step_squared", "step_squared_plus_step_cubed"])
    assert not calls
    message = str(error.value)
    assert "Remove 'step_squared', 'step_squared_plus_step_cubed'" in message
    assert "request Collect output 'sum_step_squared_plus_step_cubed'" in message
    assert message.count("Collect output") == 1
    assert dr.execute(["final", "sum_step_squared_plus_step_cubed"]) == {
        "final": 280,
        "sum_step_squared_plus_step_cubed": 280,
    }


def test_mapped_output_without_collector():
    dr = build(ad_hoc_utils.create_temporary_module(flow.number_to_repeat, flow.double))
    with pytest.raises(ValueError, match=r"Remove 'double'.*define a Collect output"):
        dr.execute(["double"], inputs={"iterations": 3})
    assert not flow._fn_call_counter


def test_default_executor_still_rejects_dynamic_nodes():
    dr = driver.Builder().with_modules(flow).build()
    with pytest.raises(driver.InvalidExecutorException, match="Default graph executor"):
        dr.execute(["double"], inputs={"iterations": 3})
    assert not flow._fn_call_counter


@pytest.mark.parametrize(("items", "total"), [([], -3), ([0], -3), ([0, 1, 2], 3)])
def test_expansion_and_collector_stay_available(dr, items, total):
    outputs = ["number_to_repeat", "summed", "unrelated"]
    inputs = {"iterations": len(items)}
    dr.validate_execution(outputs, inputs=inputs)
    assert not flow._fn_call_counter
    assert dr.execute(outputs, inputs=inputs) == {
        "number_to_repeat": items,
        "summed": total,
        "unrelated": "independent",
    }
    assert flow._fn_call_counter["double"] == len(items)


@pytest.mark.parametrize(
    ("overrides", "result", "calls"), [({"double": 7}, 7, 0), ({"number_to_repeat": 4}, 8, 1)]
)
def test_override_cuts_the_expansion(dr, overrides, result, calls):
    dr.validate_execution(["double"], overrides=overrides)
    assert dr.execute(["double"], overrides=overrides) == {"double": result}
    assert sum(flow._fn_call_counter.values()) == calls


class CustomRepeatableBlocks(GroupByRepeatableBlocks):
    pass


def test_repeatable_block_subclass_rejects_mapped_outputs():
    dr = build(flow, grouping_strategy=CustomRepeatableBlocks())
    with pytest.raises(ValueError, match="Remove 'double'.*request Collect output 'summed'"):
        dr.execute(["double"], inputs={"iterations": 3})
    assert not flow._fn_call_counter


def test_task_executor_subclass_rejects_mapped_outputs(dr):
    class CustomExecutor(driver.TaskBasedGraphExecutor):
        pass

    executor = dr.graph_executor
    dr.graph_executor = CustomExecutor(
        executor.execution_manager, executor.grouping_strategy, executor.adapter
    )
    with pytest.raises(ValueError, match="Remove 'double'"):
        dr.validate_execution(["double"], inputs={"iterations": 3})


def test_other_grouping_strategies_control_their_own_outputs():
    dr = build(flow, grouping_strategy=GroupNodesIndividually())
    dr.validate_execution(["double"], inputs={"iterations": 3})


@pytest.mark.parametrize("method", ["validate_materialization", "materialize"])
@pytest.mark.parametrize("combine", [None, base.DictResult()])
def test_materializer_points_to_mapped_dependency_and_collector(dr, tmp_path, method, combine):
    path = tmp_path / "result.pkl"
    saver = to.pickle(id="m", dependencies=["double"], combine=combine, path=str(path))
    with pytest.raises(ValueError) as error:
        getattr(dr, method)(saver, inputs={"iterations": 3})
    assert "Materializer 'm'" in str(error.value)
    assert "mapped dependency 'double'" in str(error.value)
    assert "use Collect output 'summed'" in str(error.value)
    assert not flow._fn_call_counter
    assert not path.exists()
    if method == "materialize":
        fixed = to.pickle(id="m", dependencies=["summed"], combine=combine, path=str(path))
        dr.materialize(fixed, inputs={"iterations": 3})
        assert pickle.loads(path.read_bytes()) == ({"summed": 3} if combine else 3)


def test_multiple_collectors_are_listed_as_alternatives():
    def maximum(double: Collect[int]) -> int:
        return max(double)

    dr = build(flow, ad_hoc_utils.create_temporary_module(maximum))
    with pytest.raises(ValueError, match="choose one Collect output from 'maximum', 'summed'"):
        dr.execute(["double"], inputs={"iterations": 3})
    assert not flow._fn_call_counter


def test_post_collect_output_can_also_use_expanded_items():
    def summary(number_to_repeat: int, summed: int) -> tuple:
        return number_to_repeat, summed

    dr = build(flow, ad_hoc_utils.create_temporary_module(summary))
    inputs = {"iterations": 3}
    dr.validate_execution(["summary"], inputs=inputs)
    assert dr.execute(["summary"], inputs=inputs) == {"summary": ([0, 1, 2], 3)}
    assert flow._fn_call_counter["double"] == 3


def test_decorated_saver_collects_metadata_with_a_mapped_path(tmp_path):
    def filename(double: int) -> str:
        return str(tmp_path / f"{double}.json")

    @save_to.json(path=source("filename"), output_name_="save_record")
    def record(double: int) -> dict:
        return {"value": double}

    def saved_count(save_record: Collect[dict]) -> int:
        return len(list(save_record))

    dr = build(flow, ad_hoc_utils.create_temporary_module(filename, record, saved_count))
    inputs = {"iterations": 2}
    with pytest.raises(
        ValueError, match="Remove 'save_record'.*request Collect output 'saved_count'"
    ):
        dr.execute(["save_record"], inputs=inputs)
    assert not flow._fn_call_counter
    assert dr.execute(["saved_count"], inputs=inputs) == {"saved_count": 2}
    assert sorted(path.name for path in tmp_path.iterdir()) == ["0.json", "2.json"]
