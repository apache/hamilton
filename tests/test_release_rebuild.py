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

import gzip
import zipfile

import pytest

from scripts.verify_rebuild import compare


def write_wheel(path, entries):
    with zipfile.ZipFile(path, "w") as archive:
        for key, value in entries.items():
            archive.writestr(key, value)
    return path


def test_member_order_is_immaterial(tmp_path):
    compare(
        write_wheel(tmp_path / "a.whl", {"x": "1", "y": "2"}),
        write_wheel(tmp_path / "b.whl", {"y": "2", "x": "1"}),
    )


@pytest.mark.parametrize(
    "entries",
    [{"x": "1"}, {"x": "1", "RECORD": "bad"}, {"x": "1", "RECORD": "hash", "z": "3"}],
    ids=["removed", "changed", "added"],
)
def test_detects_different_members(tmp_path, entries):
    original = write_wheel(tmp_path / "a.whl", {"x": "1", "RECORD": "hash"})
    rebuilt = write_wheel(tmp_path / "b.whl", entries)
    with pytest.raises(ValueError, match="differs"):
        compare(original, rebuilt)


def test_sdist_ignores_only_gzip_encoding(tmp_path):
    a, b = tmp_path / "a.tar.gz", tmp_path / "b.tar.gz"
    data = b"package contents" * 100
    a.write_bytes(gzip.compress(data, compresslevel=1, mtime=1))
    b.write_bytes(gzip.compress(data, compresslevel=9, mtime=2))
    compare(a, b)

    b.write_bytes(gzip.compress(data + b"changed"))
    with pytest.raises(ValueError, match="SHA512"):
        compare(a, b)
