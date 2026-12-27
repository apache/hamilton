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
import sys
from zipfile import ZipFile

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
    with pytest.raises(ValueError, match="inventory changed") as exc:
        checker.verify(files, "changed", b"report")
    assert "-known" in str(exc.value) and "+changed" in str(exc.value)
    with pytest.raises(ValueError, match="Missing or stale"):
        checker.verify(files, "known", b"report")
    files[checker.ATTRIBUTIONS] = b"report"
    checker.verify(files, "known", b"report")


def test_generated_inputs(files):
    files["assets/a.js"] = b'new Event("vite:preloadError")'
    files["css-inputs.json"] = b'["node_modules/@tailwindcss/forms"]'
    packages, _, _ = checker.bundle_inputs(files)
    assert "node_modules/vite" in packages
    assert "node_modules/@tailwindcss/forms" in packages
    assert "node_modules/@tailwindcss/typography" not in packages


@pytest.fixture
def icon_bundle(tmp_path, monkeypatch):
    monkeypatch.setattr(checker, "UI", tmp_path)
    monkeypatch.setattr(checker, "INVENTORY", tmp_path / "bundle-licenses.json")
    icons = tmp_path / "node_modules/react-icons"
    (icons / "lib").mkdir(parents=True)
    (icons / "package.json").write_text('{"name":"react-icons","version":"1","license":"MIT"}')
    (icons / "LICENSE").write_text("React Icons notice")
    entry = dict(
        id="ai", name="Ant Design Icons", license="MIT", projectUrl="project", licenseUrl="url"
    )
    manifest = icons / "lib/iconsManifest.js"
    manifest.write_text("exports.IconsManifest = " + json.dumps([entry]))
    (tmp_path / "icon-licenses").mkdir()
    (tmp_path / "icon-licenses/ai.txt").write_text("Ant UED notice")
    build = tmp_path / "build"
    build.mkdir()
    (build / "css-inputs.json").write_text("[]")
    (build / "styles.css").write_text("styles")
    (build / "app.js").write_text("chunk")
    (build / "app.js.map").write_text('{"sources":["node_modules/react-icons/ai/index.mjs"]}')
    monkeypatch.setattr(sys, "argv", ["check_licenses.py", "--update"])
    return manifest, entry


@pytest.mark.parametrize("change", [{"license": "CC BY 3.0"}, {"licenseUrl": ""}])
def test_update_rejects_unreviewed_icons(icon_bundle, change):
    manifest, entry = icon_bundle
    manifest.write_text("exports.IconsManifest = " + json.dumps([entry | change]))
    with pytest.raises(ValueError, match="Review attribution for react-icons/ai"):
        checker.main()
    assert not checker.INVENTORY.exists()


def test_update_requires_icon_notice(icon_bundle):
    (checker.UI / "icon-licenses/ai.txt").unlink()
    with pytest.raises(ValueError, match="Missing MIT notice"):
        checker.main()


def test_wheel_credits_and_sources(icon_bundle, monkeypatch):
    checker.main()
    build = checker.UI / "build"
    report = build / checker.ATTRIBUTIONS
    assert "Ant UED notice" in report.read_text()
    wheel = checker.UI / "test.whl"
    monkeypatch.setattr(sys, "argv", ["check_licenses.py", "--wheel", str(wheel)])

    def pack():
        with ZipFile(wheel, "w") as archive:
            for path in build.iterdir():
                archive.write(path, checker.WHEEL_PREFIX + path.name)

    pack()
    checker.main()
    report.write_text("stale")
    pack()
    with pytest.raises(ValueError, match="Missing or stale"):
        checker.main()
    (build / "app.js.map").write_text('{"sources": ["icons"], "sourcesContent": ["original"]}')
    pack()
    with pytest.raises(ValueError, match="Embedded source content"):
        checker.main()


def test_vite_preload_credit_excludes_build_dependencies(tmp_path, monkeypatch):
    monkeypatch.setattr(checker, "UI", tmp_path)
    vite = tmp_path / "node_modules/vite"
    vite.mkdir(parents=True)
    (vite / "package.json").write_text('{"name":"vite","version":"8","license":"MIT"}')
    (vite / "LICENSE.md").write_text(
        "Vite core notice\n# Licenses of bundled dependencies\nBuild-only notice"
    )
    inventory, report = checker.render(
        {
            "css-inputs.json": b"[]",
            "app.css": b"styles",
            "app.js": b'new Event("vite:preloadError")',
            "app.js.map": b'{"sources":[]}',
        }
    )
    assert json.loads(inventory)["packages"] == {"vite@8": "MIT"}
    assert b"Vite core notice" in report
    assert b"Build-only notice" not in report
