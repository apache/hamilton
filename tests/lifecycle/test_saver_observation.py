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
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from hamilton import driver, registry
from hamilton.ad_hoc_utils import create_temporary_module
from hamilton.function_modifiers import datasaver, save_to, source, subdag, value
from hamilton.io.data_adapters import DataSaver
from hamilton.io.materialization import to
from hamilton.lifecycle import NodeExecutionHook

SAVER_NAMES = ("decorated_export", "inline_export", "builder_export")


@dataclass
class Observation:
    name: str
    tagged: bool
    success: bool
    error: Exception | None
    result: Any


class SaverObserver(NodeExecutionHook):
    def __init__(self) -> None:
        self.observations: list[Observation] = []

    def run_before_node_execution(self, **kwargs: Any) -> None:
        pass

    def run_after_node_execution(
        self,
        *,
        node_name: str,
        node_tags: dict[str, Any],
        success: bool,
        error: Exception | None,
        result: Any,
        **kwargs: Any,
    ) -> None:
        if node_tags.get("hamilton.data_saver") is True:
            self.observations.append(
                Observation(node_name, node_tags["hamilton.data_saver"], success, error, result)
            )


def append_export(path: Path, orders: str, error: RuntimeError | None) -> dict[str, str]:
    # Each call leaves a line, so the contents also count writes.
    with path.open("a", encoding="utf-8") as output:
        output.write(f"{orders}\n")
    if error is not None:
        raise error
    return {"export": path.stem}


@dataclass
class AppendSaver(DataSaver):
    path: Path
    error: RuntimeError | None

    @classmethod
    def name(cls) -> str:
        return "saver_observation_test"

    @classmethod
    def applicable_types(cls) -> Collection[type]:
        return [str]

    def save_data(self, data: str) -> dict[str, str]:
        return append_export(self.path, data, self.error)


SaverGraph = tuple[driver.Builder, SaverObserver, dict[str, Path], RuntimeError]


@pytest.fixture
def saver_graph(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SaverGraph:
    paths = {name: tmp_path / f"{name}.txt" for name in SAVER_NAMES}
    error = RuntimeError("export failed after writing")
    monkeypatch.setitem(registry.SAVER_REGISTRY, AppendSaver.name(), [AppendSaver])

    @save_to.saver_observation_test(
        output_name_="decorated_export",
        path=value(paths["decorated_export"]),
        error=source("export_error"),
    )
    def orders() -> str:
        return "order-1"

    @datasaver()
    def inline_export(orders: str, export_error: RuntimeError | None) -> dict[str, str]:
        return append_export(paths["inline_export"], orders, export_error)

    def ordinary_metadata() -> dict[str, str]:
        return {"export": "inline_export"}

    observer = SaverObserver()
    builder = (
        driver.Builder()
        .with_modules(create_temporary_module(orders, inline_export, ordinary_metadata))
        .with_adapters(observer)
        .with_materializers(
            to.saver_observation_test(
                id="builder_export",
                dependencies=["orders"],
                path=paths["builder_export"],
                error=source("export_error"),
            ),
            to.memory(id="preview", dependencies=["orders"]),
        )
    )
    return builder, observer, paths, error


@pytest.mark.parametrize("saver", SAVER_NAMES)
@pytest.mark.parametrize("override_source", [False, True], ids=["original", "upstream_override"])
def test_observe_saver_write(saver_graph: SaverGraph, saver: str, override_source: bool) -> None:
    builder, observer, paths, _ = saver_graph
    overrides = {"orders": "replacement"} if override_source else {}
    expected_metadata = {"export": saver}

    result = builder.build().execute([saver], inputs={"export_error": None}, overrides=overrides)

    assert result[saver] == expected_metadata
    assert observer.observations == [Observation(saver, True, True, None, expected_metadata)]
    assert {name for name, path in paths.items() if path.exists()} == {saver}
    expected_contents = "replacement\n" if override_source else "order-1\n"
    assert paths[saver].read_text(encoding="utf-8") == expected_contents


@pytest.mark.parametrize("saver", SAVER_NAMES)
def test_observe_saver_failure_after_write(saver_graph: SaverGraph, saver: str) -> None:
    builder, observer, paths, error = saver_graph

    with pytest.raises(RuntimeError, match="export failed after writing") as exc_info:
        builder.build().execute([saver], inputs={"export_error": error})

    assert exc_info.value is error
    assert observer.observations == [Observation(saver, True, False, error, None)]
    assert {name for name, path in paths.items() if path.exists()} == {saver}
    assert paths[saver].read_text(encoding="utf-8") == "order-1\n"


@pytest.mark.parametrize("saver", SAVER_NAMES)
def test_overridden_saver_is_not_observed(saver_graph: SaverGraph, saver: str) -> None:
    builder, observer, paths, _ = saver_graph
    supplied_metadata = {"export": saver}

    result = builder.build().execute([saver], overrides={saver: supplied_metadata})

    assert result == {saver: supplied_metadata}
    assert observer.observations == []
    assert not any(path.exists() for path in paths.values())


def test_unrequested_savers_are_not_observed(saver_graph: SaverGraph) -> None:
    builder, observer, paths, _ = saver_graph

    result = builder.build().execute(["orders", "ordinary_metadata"])

    assert result == {"orders": "order-1", "ordinary_metadata": {"export": "inline_export"}}
    assert observer.observations == []
    assert not any(path.exists() for path in paths.values())


def test_observe_two_savers_for_the_same_source(saver_graph: SaverGraph) -> None:
    builder, observer, paths, _ = saver_graph
    names = {"decorated_export", "builder_export"}
    builder.build().execute(sorted(names), inputs={"export_error": None})

    assert sorted(observer.observations, key=lambda item: item.name) == [
        Observation(name, True, True, None, {"export": name}) for name in sorted(names)
    ]
    assert {name for name, path in paths.items() if path.exists()} == names
    for name in names:
        assert paths[name].read_text(encoding="utf-8") == "order-1\n"


def test_in_memory_saver_observation(saver_graph: SaverGraph) -> None:
    builder, observer, paths, _ = saver_graph
    assert builder.build().execute(["preview"]) == {"preview": "order-1"}
    assert observer.observations == [Observation("preview", True, True, None, "order-1")]
    assert not any(path.exists() for path in paths.values())


def test_observe_full_saver_name_in_subdag() -> None:
    @datasaver()
    def orders_export() -> dict:
        return {"export": "orders"}

    @subdag(orders_export)
    def batch(orders_export: dict) -> dict:
        return orders_export

    observer = SaverObserver()
    dr = (
        driver.Builder()
        .with_modules(create_temporary_module(batch))
        .with_adapters(observer)
        .build()
    )

    assert dr.execute(["batch"]) == {"batch": {"export": "orders"}}
    assert observer.observations == [
        Observation("batch.orders_export", True, True, None, {"export": "orders"})
    ]


def test_cached_saver_observation(saver_graph: SaverGraph, tmp_path: Path) -> None:
    builder, observer, paths, _ = saver_graph
    dr = builder.with_cache(path=tmp_path / "cache", default_saver_behavior="default").build()
    inputs = {"export_error": None}
    expected = {"export": "inline_export"}
    observed = Observation("inline_export", True, True, None, expected)

    assert dr.execute(["inline_export"], inputs=inputs) == {"inline_export": expected}
    assert paths["inline_export"].read_text(encoding="utf-8") == "order-1\n"
    assert observer.observations == [observed]

    assert dr.execute(["inline_export"], inputs=inputs) == {"inline_export": expected}
    assert paths["inline_export"].read_text(encoding="utf-8") == "order-1\n"
    assert observer.observations == [observed, observed]
