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

"""Offline tests for publication checks. No test uses the Apache SVN server."""

import contextlib
import hashlib
import io
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import release_publication as publication

PACKAGE = "apache-hamilton-ui"
VERSION = "1.2.3"
SOURCE, SDIST, WHEEL = publication.artifact_names(PACKAGE, VERSION)
STATUS = "[GNUPG:] VALIDSIG ABCD 2026-01-01"


class TestPublication(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tree = self.root / "candidate"
        self.tree.mkdir()
        for name in [SOURCE, SDIST, WHEEL]:
            (self.tree / name).write_text(name)
            (self.tree / f"{name}.asc").write_text("signature")
            (self.tree / f"{name}.sha512").write_text(hashlib.sha512(name.encode()).hexdigest())

    @patch.object(subprocess, "check_output", return_value=STATUS)
    def test_exact_artifacts(self, verify):
        record = publication.manifest(self.tree, PACKAGE, VERSION)
        self.assertEqual(verify.call_count, 3)
        self.assertEqual(
            set(record["files"]),
            {
                "apache-hamilton-ui-1.2.3-incubating-src.tar.gz",
                "apache_hamilton_ui-1.2.3.tar.gz",
                "apache_hamilton_ui-1.2.3-py3-none-any.whl",
            },
        )
        (self.tree / "old.whl").touch()
        with self.assertRaisesRegex(ValueError, "Unexpected"):
            publication.manifest(self.tree, PACKAGE, VERSION)

    def test_modified_source(self):
        (self.tree / SOURCE).write_text("changed")
        with self.assertRaisesRegex(ValueError, "SHA512"):
            publication.manifest(self.tree, PACKAGE, VERSION)

    @patch.object(
        subprocess, "check_output", side_effect=[STATUS, STATUS, STATUS.replace("ABCD", "EF12")]
    )
    def test_mixed_signers(self, verify):
        with self.assertRaisesRegex(ValueError, "common signer"):
            publication.manifest(self.tree, PACKAGE, VERSION)

    @patch.object(subprocess, "check_output", return_value=STATUS)
    def test_pypi_downloads_and_redirect(self, verify):
        record = publication.manifest(self.tree, PACKAGE, VERSION)
        base = "https://files.pythonhosted.org/"
        actual = {"urls": [{"filename": n, "url": base + n} for n in [SDIST, WHEEL]]}
        redirect = {"urls": [{}], "info": {"requires_dist": [f"{PACKAGE}=={VERSION}"]}}
        with (
            patch.object(
                publication, "pypi", side_effect=[actual, redirect, actual, redirect, actual]
            ),
            patch.object(
                publication,
                "urlopen",
                side_effect=lambda url, timeout: io.BytesIO(url.removeprefix(base).encode()),
            ),
        ):
            publication.verify_pypi(record)
            redirect["info"]["requires_dist"] = [f"{PACKAGE}==0.0.1"]
            with self.assertRaisesRegex(ValueError, "redirect"):
                publication.verify_pypi(record)
            actual["urls"][0]["url"] += "-changed"
            with self.assertRaisesRegex(ValueError, "differs"):
                publication.verify_pypi(record)

    @patch.object(subprocess, "check_output", return_value="abc123")
    def test_source_must_match_tag(self, git):
        with tarfile.open(self.tree / SOURCE, "w:gz", pax_headers={"comment": "other"}) as tar:
            tar.add(self.tree / SDIST, arcname=SDIST)
        with self.assertRaisesRegex(ValueError, "does not match"):
            publication.check_tag(self.tree / SOURCE, "tag")

    @unittest.skipUnless(
        all(shutil.which(tool) for tool in ("svn", "svnmucc", "svnadmin")),
        "requires local SVN tools",
    )
    def test_atomic_promotion(self):
        repo = self.root / "svn"
        subprocess.run(["svnadmin", "create", repo], check=True)
        parent = f"incubator/hamilton/{PACKAGE}"
        destination = f"{repo.as_uri()}/release/{parent}"
        source = f"{repo.as_uri()}/dev/{parent}/{VERSION}-RC1"
        subprocess.run(["svn", "mkdir", "--parents", "-m", "prepare", destination], check=True)
        subprocess.run(["svn", "import", "-m", "candidate", self.tree, source], check=True)
        with (
            contextlib.chdir(self.root),
            patch.object(publication, "SVN", repo.as_uri()),
            patch.object(publication, "manifest", return_value={}),
            patch.object(publication, "check_tag", return_value="abc123"),
            patch("builtins.input", return_value="yes"),
        ):
            publication.promote(PACKAGE, VERSION, "1", dry_run=True)
            self.assertEqual(subprocess.check_output(["svn", "list", destination]), b"")
            publication.promote(PACKAGE, VERSION, "1", dry_run=False)
            output = self.root / "release-dist" / PACKAGE / VERSION
            self.assertEqual((output / SDIST).read_bytes(), (self.tree / SDIST).read_bytes())
            published = subprocess.check_output(
                ["svn", "list", f"{destination}/{VERSION}"], text=True
            )
            self.assertEqual(set(published.splitlines()), {p.name for p in self.tree.iterdir()})
