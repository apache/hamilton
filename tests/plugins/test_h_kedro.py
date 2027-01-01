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

import inspect

import pandas as pd
import pytest
from kedro.pipeline import node, pipeline

from hamilton.plugins import h_kedro


def test_parse_k_node_str_output():
    def preprocess_companies(companies: pd.DataFrame) -> pd.DataFrame:
        """Preprocesses the data for companies."""
        companies["iata_approved"] = companies["iata_approved"].astype("category")
        return companies

    kedro_node = node(
        func=preprocess_companies,
        inputs="companies",
        outputs="preprocessed_companies",
        name="preprocess_companies_node",
    )
    h_nodes = h_kedro.k_node_to_h_nodes(kedro_node)
    assert len(h_nodes) == 1
    assert h_nodes[0].name == "preprocessed_companies"
    assert h_nodes[0].type == inspect.signature(preprocess_companies).return_annotation


def test_parse_k_node_list_outputs():
    def multi_outputs() -> dict:
        return dict(a=1, b=2)

    kedro_node = node(
        func=multi_outputs,
        inputs=None,
        outputs=["a", "b"],
    )
    h_nodes = h_kedro.k_node_to_h_nodes(kedro_node)
    node_names = [n.name for n in h_nodes]
    assert len(h_nodes) == 3
    assert "multi_outputs" in node_names
    assert "a" in node_names
    assert "b" in node_names


def test_parse_k_node_dict_outputs():
    def multi_outputs() -> dict:
        return dict(a=1, b=2)

    kedro_node = node(
        func=multi_outputs,
        inputs=None,
        outputs={"a": "a", "b": "b"},
    )
    h_nodes = h_kedro.k_node_to_h_nodes(kedro_node)
    node_names = [n.name for n in h_nodes]
    assert len(h_nodes) == 3
    assert "multi_outputs" in node_names
    assert "a" in node_names
    assert "b" in node_names


def _plain_tuple(x: int) -> tuple:
    return x + 1, x + 2


def _typed_tuple(x: int) -> tuple[int, int]:
    return x + 1, x + 2


def _list(x: int) -> list[int]:
    return [x + 1, x + 2]


def _dict(x: int) -> dict[str, int]:
    return {"first": x + 1, "second": x + 2}


@pytest.mark.parametrize(
    ("func", "outputs"),
    [
        (_plain_tuple, ["a", "b"]),
        (_typed_tuple, ["a", "b"]),
        (_list, ["a", "b"]),
        (_dict, {"first": "a", "second": "b"}),
    ],
)
def test_multiple_outputs_get_their_values(func, outputs):
    annotations = func.__annotations__.copy()
    kedro_pipeline = pipeline([node(func=func, inputs="x", outputs=outputs)])

    # a pipeline can be converted more than once
    for _ in range(2):
        dr = h_kedro.kedro_pipeline_to_driver(kedro_pipeline)
        assert dr.execute(["a", "b"], inputs={"x": 1}) == {"a": 2, "b": 3}
    assert func.__annotations__ == annotations


def _dict_of_one(x: int) -> dict[str, int]:
    return {"second": x + 2}


def _list_of_one(x: int) -> list[int]:
    return [x + 2]


def _double(b: int) -> int:
    return b * 2


@pytest.mark.parametrize(
    ("func", "outputs"), [(_dict_of_one, {"second": "b"}), (_list_of_one, ["b"])]
)
def test_single_output_in_a_collection_gets_its_value(func, outputs):
    kedro_pipeline = pipeline(
        [node(func=func, inputs="x", outputs=outputs), node(func=_double, inputs="b", outputs="c")]
    )
    dr = h_kedro.kedro_pipeline_to_driver(kedro_pipeline)
    assert dr.execute(["b", "c"], inputs={"x": 1}) == {"b": 3, "c": 6}


def test_empty_dict_of_outputs():
    def no_outputs(x: int) -> dict:
        return {}

    kedro_pipeline = pipeline([node(func=no_outputs, inputs="x", outputs={})])
    dr = h_kedro.kedro_pipeline_to_driver(kedro_pipeline)
    assert dr.execute(["no_outputs"], inputs={"x": 1}) == {"no_outputs": {}}


@pytest.mark.parametrize(
    ("func", "outputs", "message"),
    [
        (_plain_tuple, ["a", "b", "c"], "has 3 outputs, but it returned 2"),
        (_plain_tuple, ["a"], "has 1 outputs, but it returned 2"),
        (_double, ["a", "b"], "has a list of outputs, but it returned <class 'int'>"),
        (_dict, {"second": "b"}, "but it returned the keys"),
        (_dict, {"first": "a", "third": "b"}, "but it returned the keys"),
        (_plain_tuple, {"first": "a", "second": "b"}, "has a dictionary of outputs"),
    ],
)
def test_result_that_does_not_match_the_outputs(func, outputs, message):
    kedro_node = node(func=func, inputs="x", outputs=outputs)
    with pytest.raises(ValueError, match="Failed to save outputs"):
        kedro_node.run({"x": 1})

    names = list(outputs.values()) if isinstance(outputs, dict) else outputs
    dr = h_kedro.kedro_pipeline_to_driver(pipeline([kedro_node]))
    with pytest.raises(ValueError, match=message):
        dr.execute(names, inputs={"x": 1})
