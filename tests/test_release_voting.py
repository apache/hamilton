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

"""Offline checks for the release vote templates and voter scripts."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts import apache_release_helper
from scripts import generate_announce_email as mail

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.mark.parametrize("package", ["apache-hamilton", "apache-hamilton-ui"])
def test_vote_identifies_source_and_python_filenames(package, capsys):
    apache_release_helper.generate_email_template(package, "1.2.3", "4", "https://example.org/rc")
    email = capsys.readouterr().out
    normalized = package.replace("-", "_")
    assert f"official Apache source archive:\n  {package}-1.2.3-incubating-src.tar.gz" in email
    assert f"Python source distribution (sdist): {normalized}-1.2.3.tar.gz" in email
    assert f"Python wheel: {normalized}-1.2.3-py3-none-any.whl" in email
    for pep in ("PEP 625", "PEP 427", "PEP 440"):
        assert pep in email


class TestReleaseVotes(unittest.TestCase):
    def result(self, **overrides):
        fields = {
            "body": "ppmc",
            "thread": "https://lists.apache.org/thread/example",
            "binding": 3,
            "against": 1,
            "nonbinding": 4,
            "nonbinding_against": 2,
            "abstentions": 1,
        }
        return mail.generate_vote_result_email("sdk", "1.2.3", "4", **(fields | overrides))

    def test_tallies_preserve_objections_and_distinguish_voting_bodies(self):
        ppmc = self.result()
        self.assertIn("dev@hamilton.apache.org", ppmc)
        self.assertIn("Hamilton PPMC members opposed (-1): 1", ppmc)
        self.assertIn("Other votes opposed (-1): 2", ppmc)
        self.assertIn("Abstentions (0): 1", ppmc)
        ipmc = self.result(body="ipmc")
        self.assertIn("general@incubator.apache.org", ipmc)
        self.assertIn("Incubator PMC vote on apache-hamilton-sdk 1.2.3-incubating RC4 passed", ipmc)

    def test_nonmembers_cannot_supply_missing_quorum_or_break_ties(self):
        for yes, no in ((2, 0), (3, 3), (4, 5)):
            with self.subTest(yes=yes, no=no):
                self.assertIn("did not pass", self.result(binding=yes, against=no))

    def test_invalid_or_incomplete_tally(self):
        for invalid in ({"binding": -1}, {"nonbinding_against": -1}, {"thread": "INSERT LINK"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.result(**invalid)
        result = subprocess.run(
            [
                sys.executable,
                SCRIPTS / "generate_announce_email.py",
                "--package",
                "sdk",
                "--version",
                "1.2.3",
                "--rc",
                "0",
                "--result",
                "ipmc",
            ],
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("all five counts", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_previous_release_skips_other_packages_candidates_and_current_version(self):
        tags = """apache-hamilton-v1.9.0-incubating
apache-hamilton-v1.10.0-incubating
apache-hamilton-v1.11.0-incubating-RC0
apache-hamilton-v1.11.0-incubating
apache-hamilton-ui-v1.10.9-incubating"""
        with patch.object(subprocess, "check_output", return_value=tags):
            self.assertEqual(
                mail._previous_release("apache-hamilton-v1.11.0-incubating-RC1", "hamilton"),
                "apache-hamilton-v1.10.0-incubating",
            )

    @unittest.skipUnless(shutil.which("bash"), "requires Bash")
    def test_subpackage_versions_and_rc_are_forwarded_in_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            command = root / "verification-sub-packages.sh"
            shutil.copyfile(SCRIPTS / command.name, command)
            sub = root / "verify-sub-packages"
            sub.mkdir()
            for key in ("sdk", "ui", "lsp", "contrib"):
                (sub / f"verify_{key}.sh").write_text(f'echo "{key} $1 $2"\n')
            result = subprocess.check_output(
                ["bash", command, "2", "1.0.0", "2.0.0", "3.0.0", "4.0.0"], text=True
            )
            self.assertEqual(
                result.splitlines()[:4],
                [
                    "sdk 1.0.0 2",
                    "ui 2.0.0 2",
                    "lsp 3.0.0 2",
                    "contrib 4.0.0 2",
                ],
            )
