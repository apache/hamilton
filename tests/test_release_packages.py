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

import hashlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from pathlib import Path

import pytest

from scripts import apache_release_helper as release

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="source selection needs a Git checkout")
@pytest.mark.parametrize(
    ("key", "required"),
    [
        ("hamilton", ["hamilton/version.py", "tests/conftest.py"]),
        ("contrib", ["contrib/hamilton/contrib/contribute.py"]),
        ("sdk", ["ui/sdk/src/hamilton_sdk/__init__.py"]),
        ("lsp", ["dev_tools/language_server/hamilton_lsp/__main__.py"]),
        ("ui", ["ui/frontend/package-lock.json", "ui/frontend/package.json", "ui/admin.py"]),
    ],
)
def test_source_archives_have_legal_files_and_rebuild_inputs(key, required, tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    config = release.PACKAGE_CONFIGS[key]
    archive = release._archive_source(config, "1.2.3", tmp_path)
    prefix = f"{config['name']}-1.2.3-incubating-src"
    assert archive.name == f"{prefix}.tar.gz"
    with tarfile.open(archive) as tar:
        tar.extractall(tmp_path, filter="data")
    root = tmp_path / prefix
    for path in [
        *required,
        "LICENSE",
        "NOTICE",
        "DISCLAIMER",
        ".rat-excludes",
        "scripts/apache_release_helper.py",
    ]:
        assert (root / path).is_file()
    package = root / config["working_dir"]
    assert (package / "pyproject.toml").is_file()
    assert not (package / "hamilton_ui/build").exists()
    assert not (root / "ui/frontend/node_modules").exists()


@pytest.mark.parametrize("key", ["hamilton", "contrib"])
def test_python_entry_points_ship_their_target_modules(key):
    directory = ROOT / release.PACKAGE_CONFIGS[key]["working_dir"]
    if key == "contrib" and not (ROOT / ".git").exists() and not directory.exists():
        pytest.skip("The core source archive excludes Contrib")
    project = tomllib.loads((directory / "pyproject.toml").read_text())
    module = project["tool"]["flit"]["module"]["name"]
    for entry, target in project["project"]["scripts"].items():
        path = target.split(":")[0]
        assert path.startswith(f"{module}."), entry
        assert (directory / path.replace(".", "/")).with_suffix(".py").exists(), entry


def test_ui_staging_replaces_stale_assets_only_in_copy(tmp_path):
    original = tmp_path / "original"
    (original / "server/build").mkdir(parents=True)
    (original / "server/build/stale.js").write_text("original")
    (original / "hamilton_ui").symlink_to("server", target_is_directory=True)
    root = tmp_path / "staging"
    backend = root / "ui/backend"
    shutil.copytree(original, backend, symlinks=True)
    frontend = root / "ui/frontend"
    (frontend / "build").mkdir(parents=True)
    (frontend / "build/index.html").write_text("fresh")

    release._stage_ui_assets(root, backend, frontend)
    assert (backend / "server/build/index.html").read_text() == "fresh"
    assert not (backend / "server/build/stale.js").exists()
    assert not (original / "server/build/index.html").exists()

    (backend / "hamilton_ui").unlink()
    (backend / "hamilton_ui").symlink_to(original / "server", target_is_directory=True)
    with pytest.raises(ValueError, match="escapes"):
        release._stage_ui_assets(root, backend, frontend)
    assert (original / "server/build/stale.js").read_text() == "original"


CLI = ["--package", "hamilton", "1.2.3", "0"]
TAG = "apache-hamilton-v1.2.3-incubating-RC0"
SOURCE = "apache-hamilton-1.2.3-incubating-src.tar.gz"
SDIST = "apache_hamilton-1.2.3.tar.gz"
WHEEL = "apache_hamilton-1.2.3-py3-none-any.whl"
ARTIFACTS = {SOURCE, SDIST, WHEEL}
SIGNED = {name + suffix for name in ARTIFACTS for suffix in ("", ".asc", ".sha512")}


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    """Build a minimal project with the same archive inputs as Hamilton."""
    if not (shutil.which("flit") and shutil.which("twine")):
        pytest.skip("requires the release dependency group")
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setenv("FLIT_NO_NETWORK", "1")
    monkeypatch.setattr(release, "SVN_DEV", (tmp_path / "svn").as_uri())
    monkeypatch.setenv("GNUPGHOME", str(tmp_path / "unused-keyring"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "empty.gitconfig"))
    git("init", "-q")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.org")
    Path(".gitignore").write_text("/dist/\n")
    Path("hamilton").mkdir()
    Path("hamilton/__init__.py").touch()
    Path("hamilton/version.py").write_text("VERSION = (1, 2, 3)\n")
    Path("scripts").mkdir()
    Path("scripts/apache_release_helper.py").write_bytes(Path(release.__file__).read_bytes())
    for name in ("LICENSE", "NOTICE", "DISCLAIMER", ".rat-excludes"):
        Path(name).write_text(name)
    Path("README.md").write_text("Release test")
    Path("pyproject.toml").write_text(
        """[build-system]
requires = ["flit_core>=3.11,<4"]
build-backend = "flit_core.buildapi"
[project]
name = "apache-hamilton"
version = "1.2.3"
description = "Release test"
requires-python = ">=3.11"
readme = "README.md"
[tool.flit.module]
name = "hamilton"
[tool.flit.sdist]
include = ["scripts/**"]
"""
    )
    git("add", ".")
    git("commit", "-qm", "source")
    return root / "dist"


@pytest.fixture
def keyring(monkeypatch):
    if not (shutil.which("gpg") and shutil.which("gpgconf")):
        pytest.skip("requires GnuPG")
    # Keep the agent's socket path short, including on macOS.
    with tempfile.TemporaryDirectory() as home:
        monkeypatch.setenv("GNUPGHOME", home)
        try:
            yield
        finally:
            subprocess.run(["gpgconf", "--kill", "gpg-agent"], check=True)


@pytest.fixture
def signing_key(keyring):
    subprocess.run(
        [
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
        ],
        check=True,
    )


@pytest.fixture
def local_svn(checkout, tmp_path):
    if not all(shutil.which(tool) for tool in ("svnadmin", "svn", "svnmucc")):
        pytest.skip("requires local Subversion tools")
    repo = tmp_path / "svn"
    subprocess.run(["svnadmin", "create", repo], check=True)
    parent = f"{repo.as_uri()}/hamilton/apache-hamilton"
    subprocess.run(["svn", "mkdir", "--parents", "-m", "init", parent], check=True)
    return parent


@pytest.mark.parametrize("flags", [[], ["tester"], ["--tag"]])
def test_unsigned_release(checkout, flags):
    release.main(CLI + flags)
    assert {p.name for p in checkout.iterdir()} == ARTIFACTS
    assert git("tag") == (TAG if "--tag" in flags else "")


def test_sign_and_rebuild_without_git(checkout, signing_key, tmp_path):
    release.main(CLI + ["--sign"])
    assert not git("tag")
    assert {p.name for p in checkout.iterdir()} == SIGNED
    for name in ARTIFACTS:
        path = checkout / name
        subprocess.run(["gpg", "--verify", checkout / f"{name}.asc", path], check=True)
        assert (checkout / f"{name}.sha512").read_text().strip() == hashlib.sha512(
            path.read_bytes()
        ).hexdigest()

    with tarfile.open(checkout / SOURCE) as archive:
        archive.extractall(tmp_path, filter="data")
    root = tmp_path / SOURCE.removesuffix(".tar.gz")
    dist = root / "dist"
    dist.mkdir()
    for name in SIGNED:
        (dist / name.replace("1.2.3", "1.2.2")).touch()
    (dist / WHEEL).touch()
    (dist / "unrelated.whl").write_text("keep")
    subprocess.run(
        [sys.executable, "scripts/apache_release_helper.py", *CLI, "--rebuild"],
        cwd=root,
        check=True,
    )
    assert {p.name for p in dist.iterdir()} == {WHEEL, SDIST, "unrelated.whl"}
    for name in (WHEEL, SDIST):
        assert (dist / name).read_bytes() == (checkout / name).read_bytes()


@pytest.mark.parametrize("reuse", [False, True])
def test_upload_to_local_svn(checkout, signing_key, local_svn, reuse, capsys):
    if reuse:
        git("tag", TAG)
    release.main(CLI + ["tester", "--sign", "--upload"] + ([] if reuse else ["--tag"]))
    assert git("rev-parse", TAG) == git("rev-parse", "HEAD")
    url = f"{local_svn}/1.2.3-RC0"
    assert set(subprocess.check_output(["svn", "list", url], text=True).splitlines()) == SIGNED
    assert "[VOTE]" in capsys.readouterr().out


def test_failed_signing_keeps_previous_release(checkout, keyring, local_svn, capsys):
    checkout.mkdir()
    previous = checkout / "apache_hamilton-1.2.2.tar.gz"
    previous.write_bytes(b"previous")
    with pytest.raises(ValueError, match="Could not sign"):
        release.main(CLI + ["tester", "--sign", "--tag", "--upload"])
    assert list(checkout.iterdir()) == [previous]
    assert previous.read_bytes() == b"previous"
    assert not git("tag")
    assert not subprocess.check_output(["svn", "list", local_svn])
    assert "[VOTE]" not in capsys.readouterr().out


@pytest.mark.parametrize("tool", ["flit", "twine"])
def test_rejected_build_keeps_previous_release(checkout, tool, monkeypatch):
    project = Path("pyproject.toml")
    if tool == "flit":
        project.write_text(project.read_text().replace('name = "hamilton"', 'name = "missing"'))
    else:
        # Let Twine reject the malformed README instead of stopping at Flit.
        monkeypatch.setenv("FLIT_ALLOW_INVALID", "1")
        project.write_text(
            project.read_text().replace(
                'readme = "README.md"', 'readme = {file = "README.md", content-type = "text/x-rst"}'
            )
        )
        Path("README.md").write_text(".. invalid-directive:: error\n")
    git("commit", "-qam", "invalid package")
    checkout.mkdir()
    previous = checkout / "apache_hamilton-1.2.2.tar.gz"
    previous.write_bytes(b"previous")
    with pytest.raises(subprocess.CalledProcessError) as error:
        release.main(CLI + ["--tag"])
    assert error.value.cmd[0] == tool
    assert list(checkout.iterdir()) == [previous]
    assert previous.read_bytes() == b"previous"
    assert not git("tag")


@pytest.mark.parametrize("filename", ["README.md", "untracked.py"])
@pytest.mark.parametrize("flag", ["--tag", "--sign"])
def test_dirty_checkout_blocks_release(checkout, keyring, filename, flag):
    Path(filename).write_text("changed")
    with pytest.raises(SystemExit, match="Commit or stash"):
        release.main(CLI + [flag])
    assert not checkout.exists()
    assert not git("tag")


@pytest.mark.parametrize(
    "flags",
    [
        ["tester", "--upload"],
        ["--sign", "--upload"],
        ["--rebuild", "--sign"],
        ["--rebuild", "--tag"],
        ["tester", "--rebuild", "--sign", "--tag", "--upload"],
        ["tester", "--sign", "--tag", "--upl"],
    ],
)
def test_invalid_release_steps_fail_before_build(checkout, flags, capsys):
    git("tag", TAG)
    with pytest.raises(SystemExit) as exc:
        release.main(CLI + flags)
    assert exc.value.code == 2
    if "--upload" in flags and "--rebuild" not in flags:
        assert "--upload requires" in capsys.readouterr().err
    assert not checkout.exists()


def test_upload_requires_local_tag(checkout, keyring, local_svn):
    with pytest.raises(SystemExit, match="Missing local tag"):
        release.main(CLI + ["tester", "--sign", "--upload"])
    assert not checkout.exists()
    assert not subprocess.check_output(["svn", "list", local_svn])


def test_failed_tag_stops_before_upload(checkout, signing_key, local_svn, capsys):
    # Git cannot create refs/tags/TAG when a child ref already exists.
    git("tag", f"{TAG}/existing")
    with pytest.raises(subprocess.CalledProcessError) as error:
        release.main(CLI + ["tester", "--sign", "--tag", "--upload"])
    assert error.value.cmd[:2] == ["git", "tag"]
    assert not subprocess.check_output(["svn", "list", local_svn])
    assert "[VOTE]" not in capsys.readouterr().out


def test_failed_svn_does_not_generate_vote(checkout, signing_key, local_svn, tmp_path, capsys):
    (tmp_path / "svn").rename(tmp_path / "offline")
    with pytest.raises(subprocess.CalledProcessError) as error:
        release.main(CLI + ["tester", "--sign", "--tag", "--upload"])
    assert error.value.cmd[0] == "svnmucc"
    assert git("rev-parse", TAG) == git("rev-parse", "HEAD")
    assert "[VOTE]" not in capsys.readouterr().out
