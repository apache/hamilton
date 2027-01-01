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

from pathlib import Path

import dlt
import pandas as pd
import pyarrow as pa
import pytest
from dlt.destinations import filesystem

from hamilton.plugins.dlt_extensions import DltDestinationSaver, DltResourceLoader


def pandas_df():
    return pd.DataFrame({"a": [1, 2], "b": [1, 2]})


def iterable():
    return [{"a": 1, "b": 3}, {"a": 2, "b": 4}]


def pyarrow_table():
    col_a = pa.array([1, 2])
    col_b = pa.array([3, 4])
    return pa.Table.from_arrays([col_a, col_b], names=["a", "b"])


@pytest.mark.parametrize("data", [iterable(), pandas_df(), pyarrow_table()])
def test_dlt_destination_saver(data, tmp_path):
    save_pipe = dlt.pipeline(destination=filesystem(bucket_url=tmp_path.as_uri()))
    saver = DltDestinationSaver(pipeline=save_pipe, table_name="test_table")

    metadata = saver.save_data(data)

    assert len(metadata["dlt_metadata"]["load_packages"]) == 1
    assert metadata["dlt_metadata"]["load_packages"][0]["state"] == "loaded"
    assert Path(metadata["dlt_metadata"]["load_packages"][0]["jobs"][0]["file_path"]).exists()


def test_dlt_source_loader():
    resource = dlt.resource([{"a": 1, "b": 3}, {"a": 2, "b": 4}], name="mock_resource")
    loader = DltResourceLoader(resource=resource)

    loaded_data, metadata = loader.load_data(pd.DataFrame)

    assert len(loaded_data) == len([row for row in resource])
    assert "_dlt_load_id" in loaded_data.columns


@pytest.mark.parametrize(
    "names",
    [{"name": "mockResource"}, {"name": "mock-resource"}, {"name": "mock", "table_name": "other"}],
)
def test_dlt_source_loader_table_name_differs_from_resource_name(names):
    # the nested rows go to a child table, which is not part of the result
    rows = [{"a": 1, "nested": [{"b": 3}]}, {"a": 2, "nested": [{"b": 4}]}]
    loader = DltResourceLoader(resource=dlt.resource(rows, **names))

    loaded_data, _ = loader.load_data(pd.DataFrame)

    assert loaded_data["a"].tolist() == [1, 2]
    assert "b" not in loaded_data.columns


def test_dlt_source_loader_excludes_nested_table_with_its_own_key():
    resource = dlt.resource(
        [{"id": 1, "items": [{"sku": 23}, {"sku": 24}]}],
        name="orders",
        nested_hints={"items": dlt.mark.make_nested_hints(primary_key="sku")},
    )

    loaded_data, _ = DltResourceLoader(resource=resource).load_data(pd.DataFrame)

    assert loaded_data["id"].tolist() == [1]
    assert "sku" not in loaded_data.columns


def test_dlt_source_loader_concatenates_dynamic_tables():
    rows = [{"a": 1, "kind": "first"}, {"a": 2, "kind": "second"}]
    resource = dlt.resource(rows, name="mock", table_name=lambda row: row["kind"])

    loaded_data, _ = DltResourceLoader(resource=resource).load_data(pd.DataFrame)

    assert sorted(loaded_data["a"]) == [1, 2]
