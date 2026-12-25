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

"""Disposable local Git and GnuPG state for release tests."""

import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


@pytest.fixture
def release_checkout(tmp_path, monkeypatch):
    # A worktree would share the release manager's tags.
    repo = tmp_path / "repo"
    for var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "VIRTUAL_ENV", "PYTHONPATH"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "empty.gitconfig"))
    head = git("-C", ROOT, "rev-parse", "HEAD")
    run("git", "clone", "-q", "--shared", "--no-tags", "--no-checkout", ROOT, repo)
    monkeypatch.chdir(repo)
    git("checkout", "-q", "--detach", head)
    git("remote", "remove", "origin")
    return head


@pytest.fixture
def release_keyring(monkeypatch):
    # GPG limits socket path lengths, especially on macOS.
    with tempfile.TemporaryDirectory() as home:
        monkeypatch.setenv("GNUPGHOME", home)
        try:
            yield
        finally:
            run("gpgconf", "--kill", "gpg-agent")


@pytest.fixture
def release_signing_key(release_keyring):
    run(
        "gpg",
        "--batch",
        "--pinentry-mode",
        "loopback",
        "--passphrase",
        "",
        "--quick-generate-key",
        "Release Test <test@example.org>",
        "ed25519",
        "sign",
        "1d",
    )
