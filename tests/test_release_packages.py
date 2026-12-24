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

"""Check the package boundaries in committed source archives, without publishing anything."""

import contextlib
import subprocess
import tarfile
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import apache_release_helper as release

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless((ROOT / ".git").exists(), "source selection needs a Git checkout")
class ReleasePackages(unittest.TestCase):
    def test_source_archives_have_legal_files_and_rebuild_inputs(self):
        required = {
            "hamilton": ["hamilton/version.py", "tests/conftest.py"],
            "contrib": ["contrib/hamilton/contrib/contribute.py"],
            "sdk": ["ui/sdk/src/hamilton_sdk/__init__.py"],
            "lsp": ["dev_tools/language_server/hamilton_lsp/__main__.py"],
            "ui": ["ui/frontend/package-lock.json", "ui/frontend/package.json", "ui/admin.py"],
        }
        with contextlib.chdir(ROOT):
            for key, config in release.PACKAGE_CONFIGS.items():
                with self.subTest(package=key), tempfile.TemporaryDirectory() as tmp:
                    archive = release._archive_source(config, "1.2.3", Path(tmp))
                    prefix = f"{config['name']}-1.2.3-incubating-src"
                    self.assertEqual(archive.name, f"{prefix}.tar.gz")
                    with tarfile.open(archive) as tar:
                        tar.extractall(tmp, filter="data")
                    root = Path(tmp) / prefix
                    for path in [
                        *required[key],
                        "LICENSE",
                        "NOTICE",
                        "DISCLAIMER",
                        ".rat-excludes",
                        "scripts/apache_release_helper.py",
                    ]:
                        self.assertTrue((root / path).is_file(), path)
                    package = root / config["working_dir"]
                    self.assertTrue((package / "pyproject.toml").is_file())
                    self.assertFalse((package / "hamilton_ui/build").exists())
                    self.assertFalse((root / "ui/frontend/node_modules").exists())

    def test_python_entry_points_ship_their_target_modules(self):
        for name in ("hamilton", "contrib"):
            directory = ROOT / release.PACKAGE_CONFIGS[name]["working_dir"]
            project = tomllib.loads((directory / "pyproject.toml").read_text())
            module = project["tool"]["flit"]["module"]["name"]
            for entry, target in project["project"]["scripts"].items():
                with self.subTest(entry=entry):
                    path = target.split(":")[0]
                    self.assertTrue(path.startswith(f"{module}."))
                    self.assertTrue(
                        (directory / path.replace(".", "/")).with_suffix(".py").exists()
                    )

    def test_rebuild_never_touches_git_signing_or_svn(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):

            def fake_build(root, config, version):
                paths = [root / "package.tar.gz", root / "package.whl"]
                for path in paths:
                    path.touch()
                return paths

            with (
                patch.object(release, "_build_distributions", fake_build),
                patch.object(subprocess, "run") as run,
            ):
                outputs = release.create_release_artifacts(
                    release.PACKAGE_CONFIGS["hamilton"], "1.2.3", rebuild=True
                )
                run.assert_not_called()
                self.assertEqual([Path(p).name for p in outputs], ["package.tar.gz", "package.whl"])
