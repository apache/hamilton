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

import subprocess
import tarfile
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


def test_ui_rebuild_replaces_only_staged_assets(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    backend = tmp_path / "ui/backend"
    assets = backend / "server/build"
    assets.mkdir(parents=True)
    (backend / "hamilton_ui").symlink_to("server", target_is_directory=True)
    (backend / "pyproject.toml").touch()
    (assets / "stale.js").write_text("original")
    (tmp_path / "ui/frontend").mkdir()

    def run(command, *, cwd=None, **kwargs):
        if command == ["npm", "run", "build"]:
            (cwd / "build").mkdir()
            (cwd / "build/index.html").write_text("fresh")
        elif command[0] == "flit":
            dist = cwd / "dist"
            dist.mkdir(exist_ok=True)
            if command[-1] == "sdist":
                (dist / "apache_hamilton_ui-1.2.3.tar.gz").touch()
            else:
                staged = cwd / "hamilton_ui/build"
                assert (staged / "index.html").read_text() == "fresh"
                assert not (staged / "stale.js").exists()
                (dist / "apache_hamilton_ui-1.2.3-py3-none-any.whl").touch()

    monkeypatch.setattr(subprocess, "run", run)
    release.create_release_artifacts(release.PACKAGE_CONFIGS["ui"], "1.2.3", rebuild=True)
    assert (assets / "stale.js").read_text() == "original"
    assert not (assets / "index.html").exists()


def test_rebuild_replaces_stale_artifacts_without_git_signing_or_svn(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    dist = tmp_path / "dist"
    dist.mkdir()
    for name in (
        "apache-hamilton-1.2.2-incubating-src.tar.gz",
        "apache_hamilton-1.2.2.tar.gz",
        "apache_hamilton-1.2.2-py3-none-any.whl",
        "apache_hamilton-1.2.3-py3-none-any.whl",
    ):
        for suffix in ("", ".asc", ".sha512"):
            (dist / (name + suffix)).touch()
    (dist / "unrelated.whl").write_text("keep")

    def fake_build(root, config, version):
        paths = [
            root / "apache_hamilton-1.2.3.tar.gz",
            root / "apache_hamilton-1.2.3-py3-none-any.whl",
        ]
        for path in paths:
            path.write_text("new")
        return paths

    def unexpected_command(*args, **kwargs):
        pytest.fail(f"Unexpected command during rebuild: {args}")

    monkeypatch.setattr(release, "_build_distributions", fake_build)
    monkeypatch.setattr(subprocess, "run", unexpected_command)
    outputs = release.create_release_artifacts(
        release.PACKAGE_CONFIGS["hamilton"], "1.2.3", rebuild=True
    )
    assert {Path(p).name for p in outputs} == {
        "apache_hamilton-1.2.3.tar.gz",
        "apache_hamilton-1.2.3-py3-none-any.whl",
    }
    assert {p.name for p in dist.iterdir()} == {
        "unrelated.whl",
        "apache_hamilton-1.2.3.tar.gz",
        "apache_hamilton-1.2.3-py3-none-any.whl",
    }
    assert (dist / "apache_hamilton-1.2.3-py3-none-any.whl").read_text() == "new"


def test_failed_build_keeps_previous_artifacts(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    dist = tmp_path / "dist"
    dist.mkdir()
    previous = dist / "apache_hamilton-1.2.2-py3-none-any.whl"
    previous.write_bytes(b"previous")

    def fail_build(root, config, version):
        raise RuntimeError("build failed")

    monkeypatch.setattr(release, "_build_distributions", fail_build)
    with pytest.raises(RuntimeError, match="build failed"):
        release.create_release_artifacts(release.PACKAGE_CONFIGS["hamilton"], "1.2.3", rebuild=True)
    assert previous.read_bytes() == b"previous"


@pytest.fixture
def release_cli(tmp_path, monkeypatch):
    """Exercise real local Git tags in a disposable repo, with no network or GPG."""
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "--no-gpg-sign",
            "--allow-empty",
            "-qm",
            "source",
        ],
        check=True,
    )
    events = []
    monkeypatch.setattr(release, "get_version_from_file", lambda config: "1.2.3")
    monkeypatch.setattr(release.shutil, "which", lambda tool: tool)

    def build(config, version, *, sign, rebuild):
        events.append("signed" if sign else "unsigned")
        return ["package.whl"]

    def upload(name, version, rc, artifacts, apache_id):
        assert apache_id == "tester"
        events.append("upload")
        return "svn-url"

    monkeypatch.setattr(release, "create_release_artifacts", build)
    monkeypatch.setattr(release, "svn_upload", upload)
    monkeypatch.setattr(release, "generate_email_template", lambda *args: events.append("email"))
    return events


CLI = ["--package", "hamilton", "1.2.3", "0"]
TAG = "apache-hamilton-v1.2.3-incubating-RC0"


@pytest.mark.parametrize(
    ("flags", "events", "tags"),
    [
        ([], ["unsigned"], []),
        (["tester"], ["unsigned"], []),
        (["--sign"], ["signed"], []),
        (["--tag"], ["unsigned"], [TAG]),
        (["--sign", "--tag"], ["signed"], [TAG]),
        (["tester", "--sign", "--tag", "--upload"], ["signed", "upload", "email"], [TAG]),
    ],
)
def test_release_steps_are_opt_in(release_cli, flags, events, tags):
    release.main(CLI + flags)
    assert release_cli == events
    assert subprocess.check_output(["git", "tag"], text=True).splitlines() == tags


@pytest.mark.parametrize(
    "flags",
    [
        ["tester", "--upload"],
        ["--sign", "--upload"],
        ["tester", "--sign", "--upload"],
        ["--rebuild", "--sign"],
        ["--rebuild", "--tag"],
        ["tester", "--rebuild", "--sign", "--tag", "--upload"],
        ["tester", "--sign", "--tag", "--upl"],
    ],
)
def test_invalid_release_steps_fail_before_build(release_cli, flags):
    with pytest.raises(SystemExit) as exc:
        release.main(CLI + flags)
    assert exc.value.code
    assert not release_cli
    assert not subprocess.check_output(["git", "tag"])


def test_upload_can_reuse_local_tag(release_cli):
    release.main(CLI + ["--tag"])
    release.main(CLI + ["tester", "--sign", "--upload"])
    assert release_cli == ["unsigned", "signed", "upload", "email"]
