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

"""Fast package checks and focused CLI failures. SVN runs against a local repository."""

import shutil
import subprocess
import tarfile
import tomllib
from pathlib import Path

import pytest

from scripts import apache_release_helper as release

from tests.release_support import ROOT, git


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


VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
CLI = ["--package", "hamilton", VERSION, "0"]
TAG = f"apache-hamilton-v{VERSION}-incubating-RC0"
SOURCE = f"apache-hamilton-{VERSION}-incubating-src.tar.gz"
SDIST = f"apache_hamilton-{VERSION}.tar.gz"
WHEEL = f"apache_hamilton-{VERSION}-py3-none-any.whl"
ARTIFACTS = {SOURCE, SDIST, WHEEL}
SIGNED = {name + suffix for name in ARTIFACTS for suffix in ("", ".asc", ".sha512")}


@pytest.fixture
def checkout(tmp_path, monkeypatch, request):
    if not (ROOT / ".git").exists():
        pytest.skip("release CLI checks need a Git checkout")
    if not (shutil.which("flit") and shutil.which("twine")):
        pytest.skip("requires the release dependency group")
    request.getfixturevalue("release_checkout")
    monkeypatch.setenv("FLIT_NO_NETWORK", "1")
    monkeypatch.setattr(release, "SVN_DEV", (tmp_path / "svn").as_uri())
    monkeypatch.setenv("GNUPGHOME", str(tmp_path / "unused-keyring"))
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.org")
    return Path.cwd() / "dist"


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


@pytest.mark.parametrize("reuse", [False, True])
def test_upload_to_local_svn(checkout, release_signing_key, local_svn, reuse, capsys):
    if reuse:
        git("tag", TAG)
    release.main(CLI + ["tester", "--sign", "--upload"] + ([] if reuse else ["--tag"]))
    assert git("rev-parse", TAG) == git("rev-parse", "HEAD")
    url = f"{local_svn}/{VERSION}-RC0"
    assert set(subprocess.check_output(["svn", "list", url], text=True).splitlines()) == SIGNED
    assert "[VOTE]" in capsys.readouterr().out


def test_failed_signing_keeps_previous_release(checkout, release_keyring, local_svn, capsys):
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
def test_dirty_checkout_blocks_release(checkout, release_keyring, filename, flag):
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


def test_upload_requires_local_tag(checkout, release_keyring, local_svn):
    with pytest.raises(SystemExit, match="Missing local tag"):
        release.main(CLI + ["tester", "--sign", "--upload"])
    assert not checkout.exists()
    assert not subprocess.check_output(["svn", "list", local_svn])


def test_failed_tag_stops_before_upload(checkout, release_signing_key, local_svn, capsys):
    # Git cannot create refs/tags/TAG when a child ref already exists.
    git("tag", f"{TAG}/existing")
    with pytest.raises(subprocess.CalledProcessError) as error:
        release.main(CLI + ["tester", "--sign", "--tag", "--upload"])
    assert error.value.cmd[:2] == ["git", "tag"]
    assert not subprocess.check_output(["svn", "list", local_svn])
    assert "[VOTE]" not in capsys.readouterr().out


def test_failed_svn_does_not_generate_vote(
    checkout, release_signing_key, local_svn, tmp_path, capsys
):
    (tmp_path / "svn").rename(tmp_path / "offline")
    with pytest.raises(SystemExit, match="SVN upload failed"):
        release.main(CLI + ["tester", "--sign", "--tag", "--upload"])
    assert git("rev-parse", TAG) == git("rev-parse", "HEAD")
    assert "[VOTE]" not in capsys.readouterr().out
