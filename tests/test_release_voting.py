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
from pathlib import Path

import pytest

from scripts import apache_release_helper
from scripts import generate_announce_email as mail

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.mark.parametrize("package", ["apache-hamilton", "apache-hamilton-ui"])
def test_vote_identifies_source_and_python_filenames(package, capsys):
    apache_release_helper.generate_email_template(
        package, "1.2.3", "4", "https://example.org/rc", "123"
    )
    email = capsys.readouterr().out
    assert "https://example.org/rc@123" in email
    assert ("VITE_* and NODE_ENV" in email) == (package == "apache-hamilton-ui")
    normalized = package.replace("-", "_")
    assert f"official Apache source archive:\n  {package}-1.2.3-incubating-src.tar.gz" in email
    assert f"Python source distribution (sdist): {normalized}-1.2.3.tar.gz" in email
    assert f"Python wheel: {normalized}-1.2.3-py3-none-any.whl" in email
    for pep in ("PEP 625", "PEP 427", "PEP 440"):
        assert pep in email


def vote_result(**overrides):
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


def test_tallies_preserve_objections_and_distinguish_voting_bodies():
    ppmc = vote_result()
    assert "dev@hamilton.apache.org" in ppmc
    assert "Hamilton PPMC members opposed (-1): 1" in ppmc
    assert "Other votes opposed (-1): 2" in ppmc
    assert "Abstentions (0): 1" in ppmc
    ipmc = vote_result(body="ipmc")
    assert "general@incubator.apache.org" in ipmc
    assert "Incubator PMC vote on apache-hamilton-sdk 1.2.3-incubating RC4 passed" in ipmc


@pytest.mark.parametrize(("yes", "no"), [(2, 0), (3, 3), (4, 5)])
def test_nonmembers_cannot_supply_missing_quorum_or_break_ties(yes, no):
    assert "did not pass" in vote_result(binding=yes, against=no)


@pytest.mark.parametrize(
    "invalid", [{"binding": -1}, {"nonbinding_against": -1}, {"thread": "INSERT LINK"}]
)
def test_invalid_tally(invalid):
    with pytest.raises(ValueError):
        vote_result(**invalid)


def test_incomplete_tally():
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
    assert result.returncode == 2
    assert "all five counts" in result.stderr
    assert result.stdout == ""


def test_previous_release_skips_other_packages_candidates_and_current_version(monkeypatch):
    tags = """apache-hamilton-v1.9.0-incubating
apache-hamilton-v1.10.0-incubating
apache-hamilton-v1.11.0-incubating-RC0
apache-hamilton-v1.11.0-incubating
apache-hamilton-ui-v1.10.9-incubating"""
    monkeypatch.setattr(subprocess, "check_output", lambda *args, **kwargs: tags)
    assert (
        mail._previous_release("apache-hamilton-v1.11.0-incubating-RC1", "hamilton")
        == "apache-hamilton-v1.10.0-incubating"
    )


@pytest.mark.skipif(not shutil.which("bash"), reason="requires Bash")
def test_subpackage_versions_and_rc_are_forwarded_in_order(tmp_path):
    command = tmp_path / "verification-sub-packages.sh"
    shutil.copyfile(SCRIPTS / command.name, command)
    sub = tmp_path / "verify-sub-packages"
    sub.mkdir()
    for key in ("sdk", "ui", "lsp", "contrib"):
        (sub / f"verify_{key}.sh").write_text(f'echo "{key} $1 $2 $3 $4"\n')
    result = subprocess.check_output(
        ["bash", command, "2", "1.0.0@101", "2.0.0@102", "3.0.0@103", "4.0.0@104"], text=True
    )
    assert result.splitlines()[:4] == [
        "sdk 1.0.0 2 --revision 101",
        "ui 2.0.0 2 --revision 102",
        "lsp 3.0.0 2 --revision 103",
        "contrib 4.0.0 2 --revision 104",
    ]


@pytest.mark.skipif(not shutil.which("bash"), reason="requires Bash")
@pytest.mark.parametrize("args", [[], ["--revision", "HEAD"], ["--revision", "123"]])
def test_voter_export_requires_numeric_revision(tmp_path, args):
    # Stop at the SVN boundary. No downloads or build commands should run.
    result = subprocess.run(
        [
            "bash",
            "-euc",
            """
        source "$1"
        shift
        svn() { echo "$@"; return 42; }
        verify_hamilton_candidate lsp 1.2.3 4 "$@"
        """,
            "voter",
            SCRIPTS / "verify_candidate.sh",
            *args,
        ],
        env={"TMPDIR": str(tmp_path), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )
    if args == ["--revision", "123"]:
        assert result.returncode == 42
        assert "/apache-hamilton-lsp/1.2.3-RC4@123 " in result.stdout
    else:
        assert result.returncode == 2
        assert "export" not in result.stdout
