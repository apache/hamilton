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


def test_single_dict_output_gets_the_value_of_its_key():
    kedro_pipeline = pipeline([node(func=_dict, inputs="x", outputs={"second": "b"})])
    dr = h_kedro.kedro_pipeline_to_driver(kedro_pipeline)
    assert dr.execute(["b"], inputs={"x": 1}) == {"b": 3}
