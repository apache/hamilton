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

import tempfile
import unittest
import zipfile
from pathlib import Path

from scripts.verify_rebuild import compare


class RebuildTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def wheel(self, name, entries):
        path = self.root / name
        with zipfile.ZipFile(path, "w") as archive:
            for key, value in entries.items():
                archive.writestr(key, value)
        return path

    def test_member_order_is_immaterial(self):
        compare(
            self.wheel("a.whl", {"x": "1", "y": "2"}), self.wheel("b.whl", {"y": "2", "x": "1"})
        )

    def test_detects_added_removed_and_changed_members(self):
        original = self.wheel("a.whl", {"x": "1", "RECORD": "hash"})
        for entries in (
            {"x": "1"},
            {"x": "1", "RECORD": "bad"},
            {"x": "1", "RECORD": "hash", "z": "3"},
        ):
            with self.subTest(entries=entries), self.assertRaisesRegex(ValueError, "differs"):
                compare(original, self.wheel("b.whl", entries))

    def test_sdist_exact_bytes(self):
        a, b = self.root / "a.tar.gz", self.root / "b.tar.gz"
        a.write_bytes(b"abc")
        b.write_bytes(b"abd")
        with self.assertRaisesRegex(ValueError, "SHA512"):
            compare(a, b)
