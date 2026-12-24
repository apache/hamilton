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

import check_licenses as checker
import pytest


@pytest.fixture
def files():
    return {
        "css-inputs.json": b'["node_modules/reactflow/base.css"]',
        "assets/styles.css": b"styles",
        "assets/a.js": b"chunk",
        "assets/a.js.map": b'{"sources":["../../node_modules/react/index.js"]}',
        "assets/b.js": b"chunk",
        "assets/b.js.map": b'{"sources":["../../node_modules/a/node_modules/@b/c/d.js"]}',
        "assets/rolldown-runtime-abc.js": b"runtime",
        "assets/font.woff": b"font",
    }


def test_every_chunk_and_static_asset(files):
    packages, _, assets = checker.bundle_inputs(files)
    for path in ("react", "a/node_modules/@b/c", "rolldown", "reactflow"):
        assert "node_modules/" + path in packages
    assert "assets/font.woff" in assets


def test_missing_map(files):
    del files["assets/b.js.map"]
    with pytest.raises(ValueError, match="Missing source map"):
        checker.bundle_inputs(files)


def test_invalid_map_paths():
    with pytest.raises(ValueError, match="Invalid npm"):
        checker.package_path("../../node_modules/../../outside/x.js")


def test_license_decision_and_text_required(tmp_path):
    manifest = tmp_path / "package.json"
    data = {"name": "dep", "version": "1", "license": "UNKNOWN"}
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="Review license"):
        checker.package_license(tmp_path)
    data["license"] = "MIT"
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="Missing license text"):
        checker.package_license(tmp_path)
    (tmp_path / "LICENSE.md").write_text("MIT")
    (tmp_path / "NOTICE").write_text("Upstream attribution")
    assert "Upstream attribution" in checker.package_license(tmp_path)[2]


def test_reviewed_inventory_and_packaged_text_must_match(files, tmp_path, monkeypatch):
    inventory = tmp_path / "inventory"
    inventory.write_text("known")
    monkeypatch.setattr(checker, "INVENTORY", inventory)
    with pytest.raises(ValueError, match="inventory changed"):
        checker.verify(files, "changed", b"report")
    with pytest.raises(ValueError, match="Missing or stale"):
        checker.verify(files, "known", b"report")
    files[checker.ATTRIBUTIONS] = b"report"
    checker.verify(files, "known", b"report")
