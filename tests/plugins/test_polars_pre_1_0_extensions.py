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

import io
import pathlib

import polars as pl
import polars.testing
import pytest
from packaging import version

if version.Version(pl.__version__) >= version.Version("1.0.0"):
    pytest.skip(
        "the pre-1.0 adapters are registered only below Polars 1.0", allow_module_level=True
    )

from hamilton.plugins.polars_pre_1_0_0_extension import PolarsJSONReader, PolarsJSONWriter


@pytest.fixture
def df() -> pl.DataFrame:
    return pl.DataFrame({"a": [1, 2], "b": [3, 4]})


@pytest.mark.parametrize("path_type", [str, pathlib.Path])
def test_polars_json_path(df: pl.DataFrame, tmp_path: pathlib.Path, path_type) -> None:
    file = path_type(tmp_path / "test.json")
    write_metadata = PolarsJSONWriter(file=file).save_data(df)
    df2, read_metadata = PolarsJSONReader(source=file).load_data(pl.DataFrame)

    polars.testing.assert_frame_equal(df, df2)
    assert write_metadata["file_metadata"]["path"] == str(file)
    assert write_metadata["dataframe_metadata"]["rows"] == 2
    assert read_metadata["file_metadata"]["path"] == str(file)


def test_polars_json_file_objects(df: pl.DataFrame) -> None:
    buffer = io.BytesIO()
    write_metadata = PolarsJSONWriter(file=buffer).save_data(df)

    assert not buffer.closed
    buffer.seek(0)
    df2, read_metadata = PolarsJSONReader(source=buffer).load_data(pl.DataFrame)

    polars.testing.assert_frame_equal(df, df2)
    for metadata in (write_metadata, read_metadata):
        assert "file_metadata" not in metadata
        assert metadata["dataframe_metadata"]["rows"] == 2
        assert metadata["dataframe_metadata"]["column_names"] == ["a", "b"]


def test_polars_json_bytes_source(df: pl.DataFrame) -> None:
    df2, metadata = PolarsJSONReader(source=df.write_json().encode()).load_data(pl.DataFrame)

    polars.testing.assert_frame_equal(df, df2)
    assert "file_metadata" not in metadata
    assert metadata["dataframe_metadata"]["rows"] == 2
    assert metadata["dataframe_metadata"]["column_names"] == ["a", "b"]
