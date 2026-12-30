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

import json
from pathlib import Path

import pytest

from hamilton import driver
from hamilton.ad_hoc_utils import create_temporary_module
from hamilton.function_modifiers import datasaver
from hamilton.io.materialization import to
from hamilton.lifecycle import NodeExecutionHook
from hamilton.plugins.h_experiments import ExperimentTracker


@pytest.mark.parametrize("failure_stage", ["saver", "pre_hook"])
def test_experiment_tracker_restores_directory_after_saver_failure(
    tmp_path, monkeypatch, failure_stage
):
    @datasaver()
    def failing_export() -> dict:
        raise RuntimeError("saver failed")

    class BeforeHook(NodeExecutionHook):
        def run_before_node_execution(self, **kwargs):
            if failure_stage == "pre_hook":
                raise RuntimeError("pre_hook failed")

        def run_after_node_execution(self, **kwargs):
            pass

    monkeypatch.chdir(tmp_path)
    tracker = ExperimentTracker("orders", base_directory="results")
    caller_directory = tmp_path / "caller"
    caller_directory.mkdir()
    monkeypatch.chdir(caller_directory)
    dr = (
        driver.Builder()
        .with_modules(create_temporary_module(failing_export))
        .with_adapters(tracker, BeforeHook())
        .build()
    )

    with pytest.raises(RuntimeError, match=f"{failure_stage} failed"):
        dr.execute(["failing_export"])

    assert Path.cwd() == caller_directory
    run = json.loads(tracker.cache.read(tracker.run_id))
    assert run["success"] is False
    assert run["materialized"] == []


def test_experiment_tracker_records_only_file_artifacts(tmp_path, monkeypatch):
    @datasaver()
    def missing_path() -> dict:
        return {"file_metadata": {}}

    def preview_data() -> dict:
        return {"path": "preview-only.txt"}

    def orders() -> str:
        return "order-1"

    def caller_directory(missing_path: dict) -> str:
        return str(Path.cwd())

    tracker = ExperimentTracker("orders", base_directory=str(tmp_path))
    monkeypatch.chdir(tmp_path)
    dr = (
        driver.Builder()
        .with_modules(create_temporary_module(missing_path, orders, preview_data, caller_directory))
        .with_materializers(
            to.memory(id="preview", dependencies=["orders"]),
            to.memory(id="mapping", dependencies=["preview_data"]),
            to.file(id="file_export", dependencies=["orders"], path="orders.txt"),
        )
        .with_adapters(tracker)
        .build()
    )

    results = dr.execute(["missing_path", "preview", "mapping", "file_export", "caller_directory"])

    assert results["caller_directory"] == str(tmp_path)
    assert results["mapping"] == {"path": "preview-only.txt"}
    assert results["preview"] == "order-1"
    assert results["missing_path"] == {"file_metadata": {}}
    assert Path.cwd() == tmp_path
    path = tracker.run_directory / "orders.txt"
    assert path.read_text(encoding="utf-8") == "order-1"
    assert [entry.path for entry in tracker.materializers] == [str(path)]
