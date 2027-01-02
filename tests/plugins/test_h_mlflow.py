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

import os
import pickle
import typing
from unittest.mock import MagicMock, call, patch

import pytest

pytest.importorskip("mlflow")

from hamilton import driver, graph_types
from hamilton.ad_hoc_utils import create_temporary_module
from hamilton.function_modifiers import datasaver
from hamilton.io.materialization import to
from hamilton.plugins.h_mlflow import MLFlowTracker


@patch("hamilton.plugins.h_mlflow.mlflow")
def test_mlflow_tracker_none_inputs_config(mock_mlflow):
    tracker = MLFlowTracker(experiment_name="test")
    tracker.client = MagicMock()

    dummy_graph = MagicMock(spec=graph_types.HamiltonGraph)
    dummy_graph.version = "1.0"
    dummy_graph.nodes = []
    tracker.config = None

    tracker.run_before_graph_execution(
        run_id="1", final_vars=["spend"], inputs=None, graph=dummy_graph
    )

    tracker.client.log_param.assert_not_called()


@patch("hamilton.plugins.h_mlflow.mlflow")
def test_mlflow_tracker_status_success(mock_mlflow):
    tracker = MLFlowTracker(experiment_name="test")
    tracker.client = MagicMock()
    tracker.run_id = "1"

    tracker.run_after_graph_execution(success=True)

    tracker.client.set_terminated.assert_called_once_with("1", status="FINISHED")
    mock_mlflow.end_run.assert_called_once_with(status="FINISHED")


@patch("hamilton.plugins.h_mlflow.mlflow")
def test_mlflow_tracker_status_failure(mock_mlflow):
    tracker = MLFlowTracker(experiment_name="test")
    tracker.client = MagicMock()
    tracker.run_id = "1"

    tracker.run_after_graph_execution(success=False)

    tracker.client.set_terminated.assert_called_once_with("1", status="FAILED")
    mock_mlflow.end_run.assert_called_once_with(status="FAILED")


@patch("hamilton.plugins.h_mlflow.mlflow")
def test_mlflow_tracker_preserves_saver_failure(mock_mlflow):
    @datasaver()
    def failing_export() -> dict:
        raise RuntimeError("export failed")

    tracker = MLFlowTracker()
    dr = (
        driver.Builder()
        .with_modules(create_temporary_module(failing_export))
        .with_adapters(tracker)
        .build()
    )

    with pytest.raises(RuntimeError, match="export failed"):
        dr.execute(["failing_export"])

    tracker.client.log_artifact.assert_not_called()
    mock_mlflow.end_run.assert_called_once_with(status="FAILED")


@patch("hamilton.plugins.h_mlflow.mlflow")
def test_mlflow_tracker_logs_only_file_artifacts(mock_mlflow, tmp_path):
    @datasaver()
    def missing_path() -> dict:
        return {"file_metadata": {}}

    def preview_data() -> dict:
        return {"path": "preview-only.txt"}

    def orders() -> str:
        return "order-1"

    path = str(tmp_path / "orders.txt")
    tracker = MLFlowTracker()
    dr = (
        driver.Builder()
        .with_modules(create_temporary_module(missing_path, orders, preview_data))
        .with_materializers(
            to.memory(id="preview", dependencies=["orders"]),
            to.memory(id="mapping", dependencies=["preview_data"]),
            to.file(id="file_export", dependencies=["orders"], path=path),
        )
        .with_adapters(tracker)
        .build()
    )

    results = dr.execute(["missing_path", "preview", "mapping", "file_export"])

    assert results["mapping"] == {"path": "preview-only.txt"}
    assert results["preview"] == "order-1"
    assert results["missing_path"] == {"file_metadata": {}}
    tracker.client.log_artifact.assert_called_once_with(tracker.run_id, path, "file_export")
    mock_mlflow.end_run.assert_called_once_with(status="FINISHED")


@patch("hamilton.plugins.h_mlflow.mlflow")
def test_mlflow_tracker_logs_final_vars_by_type(mock_mlflow, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)

    def summary() -> str:
        return "café \u2713"

    def metrics() -> dict:
        return {"acc": 0.9}

    def typed_metrics() -> dict[str, int]:
        return {"count": 3}

    def bare_typing_dict() -> typing.Dict:  # noqa: UP006 - bare typing.Dict is what is under test
        return {"ok": 1}

    def optional_str() -> str | None:
        return None

    def payload() -> tuple:
        return (1, 2, {3})

    uploaded_pickles = []

    def capture_artifact(run_id, local_path):
        assert os.path.dirname(local_path) != str(tmp_path)
        with open(local_path, "rb") as f:
            uploaded_pickles.append(
                (run_id, os.path.basename(local_path), pickle.load(f), local_path)
            )

    tracker = MLFlowTracker()
    tracker.client.log_artifact.side_effect = capture_artifact
    dr = (
        driver.Builder()
        .with_modules(
            create_temporary_module(
                summary, metrics, typed_metrics, bare_typing_dict, optional_str, payload
            )
        )
        .with_adapters(tracker)
        .build()
    )

    dr.execute(
        ["summary", "metrics", "typed_metrics", "bare_typing_dict", "optional_str", "payload"]
    )

    tracker.client.log_text.assert_called_once_with(tracker.run_id, "café \u2713", "summary.txt")
    assert not (tmp_path / "summary.txt").exists()
    artifact_dict_calls = [
        c
        for c in tracker.client.log_dict.call_args_list
        if c.args[2] not in ("config.json", "hamilton_graph.json")
    ]
    assert artifact_dict_calls == [
        call(tracker.run_id, {"acc": 0.9}, "metrics.json"),
        call(tracker.run_id, {"count": 3}, "typed_metrics.json"),
        call(tracker.run_id, {"ok": 1}, "bare_typing_dict.json"),
    ]
    assert [(rid, name, value) for rid, name, value, _ in uploaded_pickles] == [
        (tracker.run_id, "optional_str.pickle", None),
        (tracker.run_id, "payload.pickle", (1, 2, {3})),
    ]
    assert list(tmp_path.iterdir()) == []
    assert all(not os.path.exists(path) for _, _, _, path in uploaded_pickles)


@patch("hamilton.plugins.h_mlflow.mlflow")
def test_mlflow_tracker_pickles_dict_when_log_dict_raises_type_error(
    mock_mlflow, monkeypatch, tmp_path
):
    monkeypatch.chdir(tmp_path)

    def non_json_dict() -> dict:
        return {(1, 2): "val"}

    def reject_non_json(run_id, dictionary, artifact_file):
        if artifact_file == "non_json_dict.json":
            raise TypeError("not JSON serializable")

    uploaded_pickles = []

    def capture_artifact(run_id, local_path):
        assert os.path.dirname(local_path) != str(tmp_path)
        with open(local_path, "rb") as f:
            uploaded_pickles.append(
                (run_id, os.path.basename(local_path), pickle.load(f), local_path)
            )

    tracker = MLFlowTracker()
    tracker.client.log_dict.side_effect = reject_non_json
    tracker.client.log_artifact.side_effect = capture_artifact
    dr = (
        driver.Builder()
        .with_modules(create_temporary_module(non_json_dict))
        .with_adapters(tracker)
        .build()
    )

    dr.execute(["non_json_dict"])

    assert call(tracker.run_id, {(1, 2): "val"}, "non_json_dict.json") in (
        tracker.client.log_dict.call_args_list
    )
    assert [(rid, name, value) for rid, name, value, _ in uploaded_pickles] == [
        (tracker.run_id, "non_json_dict.pickle", {(1, 2): "val"})
    ]
    assert list(tmp_path.iterdir()) == []
    assert not os.path.exists(uploaded_pickles[0][3])


@patch("hamilton.plugins.h_mlflow.mlflow")
def test_mlflow_tracker_preserves_metadata_on_colliding_dict_nodes(mock_mlflow):
    def config() -> dict:
        return {"user_data": "from-node"}

    def hamilton_graph() -> dict:
        return {"user_graph": "from-node"}

    tracker = MLFlowTracker()
    dr = (
        driver.Builder()
        .with_modules(create_temporary_module(config, hamilton_graph))
        .with_adapters(tracker)
        .build()
    )

    dr.execute(["config", "hamilton_graph"])

    assert tracker.client.log_dict.call_args_list[0] == call(tracker.run_id, {}, "config.json")
    assert tracker.client.log_dict.call_args_list[1].args[2] == "hamilton_graph.json"
    assert tracker.client.log_dict.call_args_list[2:] == [
        call(tracker.run_id, {"user_data": "from-node"}, "final_vars/config.json"),
        call(tracker.run_id, {"user_graph": "from-node"}, "final_vars/hamilton_graph.json"),
    ]
