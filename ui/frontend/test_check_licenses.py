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
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import check_licenses as checker


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.files = {
            "css-inputs.json": b'["node_modules/reactflow/base.css"]',
            "assets/styles.css": b"styles",
            "assets/a.js": b"chunk",
            "assets/a.js.map": b'{"sources":["../../node_modules/react/index.js"]}',
            "assets/b.js": b"chunk",
            "assets/b.js.map": b'{"sources":["../../node_modules/a/node_modules/@b/c/d.js"]}',
            "assets/rolldown-runtime-abc.js": b"runtime",
            "assets/font.woff": b"font",
        }

    def test_every_chunk_and_static_asset(self):
        packages, _, assets = checker.bundle_inputs(self.files)
        for path in ("react", "a/node_modules/@b/c", "rolldown", "reactflow"):
            self.assertIn("node_modules/" + path, packages)
        self.assertIn("assets/font.woff", assets)

    def test_missing_map(self):
        del self.files["assets/b.js.map"]
        with self.assertRaisesRegex(ValueError, "Missing source map"):
            checker.bundle_inputs(self.files)

    def test_invalid_map_paths(self):
        with self.assertRaisesRegex(ValueError, "Invalid npm"):
            checker.package_path("../../node_modules/../../outside/x.js")

    def test_license_decision_and_text_required(self):
        with tempfile.TemporaryDirectory() as temp:
            package = Path(temp)
            manifest = package / "package.json"
            data = {"name": "dep", "version": "1", "license": "UNKNOWN"}
            manifest.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "Review license"):
                checker.package_license(package)
            data["license"] = "MIT"
            manifest.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "Missing license text"):
                checker.package_license(package)
            (package / "LICENSE.md").write_text("MIT")
            (package / "NOTICE").write_text("Upstream attribution")
            self.assertIn("Upstream attribution", checker.package_license(package)[2])

    def test_reviewed_inventory_and_packaged_text_must_match(self):
        with patch.object(checker, "INVENTORY") as inventory:
            inventory.read_text.return_value = "known"
            with self.assertRaisesRegex(ValueError, "inventory changed"):
                checker.verify(self.files, "changed", b"report")
            with self.assertRaisesRegex(ValueError, "Missing or stale"):
                checker.verify(self.files, "known", b"report")
            self.files[checker.ATTRIBUTIONS] = b"report"
            checker.verify(self.files, "known", b"report")
