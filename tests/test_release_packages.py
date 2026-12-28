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

"""Rehearse the documented release from committed sources, without publishing."""

import hashlib
import os
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
import zipfile
from contextlib import contextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROJECTS = {
    "hamilton": ".",
    "sdk": "ui/sdk",
    "ui": "ui/backend",
    "lsp": "dev_tools/language_server",
    "contrib": "contrib",
}
HELPER = "scripts/apache_release_helper.py"


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


@pytest.fixture
def checkout(tmp_path, monkeypatch):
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
    run("uv", "venv", "--python", "3.11")
    monkeypatch.setenv("VIRTUAL_ENV", str(Path.cwd() / ".venv"))
    monkeypatch.setenv("PATH", f"{Path.cwd()}/.venv/bin{os.pathsep}{os.environ['PATH']}")
    run("uv", "pip", "install", "--group", "release", "--no-sources")
    assert not git("status", "--porcelain")
    return head


@contextmanager
def temporary_keyring():
    # GPG limits socket path lengths, especially on macOS.
    with tempfile.TemporaryDirectory() as home, pytest.MonkeyPatch.context() as env:
        env.setenv("GNUPGHOME", home)
        try:
            yield
        finally:
            run("gpgconf", "--kill", "gpg-agent")


@pytest.fixture
def signing_key():
    with temporary_keyring():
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
        yield


@pytest.mark.parametrize("key", PROJECTS)
def test_complete_release(key, checkout, signing_key, rat_jar, tmp_path, monkeypatch):
    project = Path(PROJECTS[key]) / "pyproject.toml"
    version = tomllib.loads(project.read_text())["project"]["version"]
    name = "apache-hamilton" if key == "hamilton" else f"apache-hamilton-{key}"
    dist = project.resolve().parent / "dist"
    source = dist / f"{name}-{version}-incubating-src.tar.gz"
    stem = f"{name.replace('-', '_')}-{version}"
    sdist = dist / f"{stem}.tar.gz"
    wheel = dist / f"{stem}-py3-none-any.whl"
    artifacts = (source, sdist, wheel)
    tag = f"{name}-v{version}-incubating-RC0"

    # A rerun must remove old artifacts, including stale signatures.
    dist.mkdir(exist_ok=True)
    (dist / f"{name}-0.0.0-incubating-src.tar.gz.asc").touch()
    run("python", HELPER, "--package", key, version, "0", "--sign", "--tag")
    assert git("rev-parse", f"refs/tags/{tag}^{{commit}}") == checkout
    assert set(dist.iterdir()) == {
        Path(f"{path}{suffix}") for path in artifacts for suffix in ("", ".asc", ".sha512")
    }
    for path in artifacts:
        run("gpg", "--verify", f"{path}.asc", path)
        with path.open("rb") as stream:
            assert (
                Path(f"{path}.sha512").read_text().strip()
                == hashlib.file_digest(stream, "sha512").hexdigest()
            )
    with tarfile.open(source) as archive:
        assert archive.pax_headers["comment"] == checkout
        prefix = source.name.removesuffix(".tar.gz")
        for filename in ("LICENSE", "NOTICE", "DISCLAIMER", ".rat-excludes", HELPER):
            assert archive.getmember(f"{prefix}/{filename}").isfile()

    run("twine", "check", sdist, wheel)
    run(*license_command(dist, rat_jar))
    if key == "lsp":
        # A user building the sdist with plain Flit must get the same wheel license.
        with tarfile.open(sdist) as archive:
            archive.extractall(tmp_path, filter="data")
        unpacked = tmp_path / stem
        run("flit", "build", "--no-use-vcs", "--format", "wheel", cwd=unpacked)
        expected = (project.parent / "LICENSE-wheel").read_bytes()
        for path in (wheel, unpacked / "dist" / wheel.name):
            with zipfile.ZipFile(path) as archive:
                licenses = f"{stem}.dist-info/licenses"
                assert archive.read(f"{licenses}/LICENSE-wheel") == expected
                assert f"{licenses}/LICENSE" not in archive.namelist()

    with tarfile.open(source) as archive:
        archive.extractall(tmp_path, filter="data")
    root = tmp_path / prefix
    if key == "ui":
        # A voter's local frontend settings must not change the release.
        monkeypatch.setenv("VITE_USE_POSTHOG", "true")
        monkeypatch.setenv("NODE_ENV", "production")
    run("python", HELPER, "--rebuild", "--package", key, version, "0", cwd=root)
    rebuilt = root / PROJECTS[key] / "dist"
    for artifact in (sdist, wheel):
        assert (rebuilt / artifact.name).read_bytes() == artifact.read_bytes()
    if key == "lsp":
        # Exercise the voter CLI on a copy of the signed LSP candidate.
        check_rebuild_cli(shutil.copytree(dist, tmp_path / "candidate"), version)
    assert git("rev-parse", "HEAD") == checkout
    assert not git("status", "--porcelain")


def check_rebuild_cli(dist, version):
    command = [
        "python",
        "scripts/verify_rebuild.py",
        "--package",
        "lsp",
        version,
        "--artifacts-dir",
        dist,
    ]
    sdist = dist / f"apache_hamilton_lsp-{version}.tar.gz"
    wheel = next(dist.glob("*.whl"))
    output = subprocess.check_output(command, text=True)
    for artifact in (sdist, wheel):
        assert f"Matched {artifact.name}" in output

    extra = "hamilton_lsp/unexpected.py"
    with zipfile.ZipFile(wheel, "a") as archive:
        archive.writestr(extra, "unexpected")
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode != 0
    assert f"Matched {sdist.name}" in result.stdout
    assert extra in result.stderr

    # Change the candidate sdist too. Both differences must survive one run.
    with tarfile.open(sdist, "w:gz") as archive:
        archive.addfile(tarfile.TarInfo("unexpected.py"))
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode != 0
    assert sdist.name in result.stderr and "SHA512 differs" in result.stderr
    assert extra in result.stderr


@pytest.fixture(scope="session")
def rat_jar(tmp_path_factory):
    jar = tmp_path_factory.mktemp("rat") / "apache-rat-0.18.jar"
    run(
        "curl",
        "-fsSL",
        "--retry",
        "3",
        "-o",
        jar,
        f"https://repo.maven.apache.org/maven2/org/apache/rat/apache-rat/0.18/{jar.name}",
    )
    return jar


def license_command(dist, jar):
    return [
        "python",
        "scripts/verify_apache_artifacts.py",
        "licenses",
        "--artifacts-dir",
        dist,
        "--rat-jar",
        jar,
    ]


def test_licenses_rejects_invalid_release(checkout, rat_jar, tmp_path):
    project = Path(PROJECTS["lsp"])
    version = tomllib.loads((project / "pyproject.toml").read_text())["project"]["version"]
    run("python", HELPER, "--package", "lsp", version, "0")
    dist = project / "dist"
    source = f"apache-hamilton-lsp-{version}-incubating-src.tar.gz"
    sdist = f"apache_hamilton_lsp-{version}.tar.gz"

    def expect_failure(artifacts, *messages, jar=rat_jar):
        result = subprocess.run(license_command(artifacts, jar), capture_output=True, text=True)
        output = result.stdout + result.stderr
        assert result.returncode != 0, output
        for message in messages:
            assert message in output, output

    bad_jar = tmp_path / "corrupt.jar"
    bad_jar.write_bytes(rat_jar.read_bytes()[:100])
    expect_failure(dist, "SHA256 mismatch", jar=bad_jar)

    # Change only one member of one archive per invocation of the voter CLI.
    for index, (archive, member) in enumerate(
        [
            (source, "scripts/new_check.sh"),
            (sdist, "scripts/new_check.sh"),
            (sdist, "tests/unlicensed.py"),
            (source, f"{project}/LICENSE-wheel"),
            (sdist, "LICENSE-wheel"),
            (source, f"{project}/tests/ls_setup.py"),
            (sdist, "tests/ls_setup.py"),
        ]
    ):
        case = tmp_path / str(index)
        artifacts = shutil.copytree(dist, case / "dist")
        with tarfile.open(artifacts / archive) as tar:
            tar.extractall(case, filter="data")
        root = case / archive.removesuffix(".tar.gz")
        target = root / member
        if target.suffix == ".sh":
            target.parent.mkdir(exist_ok=True)
            target.write_text("#!/bin/sh\necho hello\n")
        elif target.name == "unlicensed.py":
            target.write_text("print('hello')\n")
        elif target.name == "LICENSE-wheel":
            shutil.copyfile(target.with_name("LICENSE"), target)
        else:
            target.unlink()
        with tarfile.open(artifacts / archive, "w:gz") as tar:
            tar.add(root, arcname=root.name)

        if target.suffix == ".sh":
            expect_failure(artifacts, f"Missing header: {member}")
        elif target.name == "unlicensed.py":
            expect_failure(artifacts, member)
        else:
            expect_failure(artifacts, archive, member)

    # Substitute the source license in a real wheel, leaving both tarballs intact.
    wheel = next(dist.glob("*.whl"))
    with zipfile.ZipFile(wheel) as archive:
        archive.extractall(tmp_path / "wheel")
    member = next((tmp_path / "wheel").glob("*.dist-info/licenses/LICENSE-wheel"))
    shutil.copyfile(project / "LICENSE", member)
    shutil.make_archive(str(tmp_path / "changed"), "zip", tmp_path / "wheel")
    (tmp_path / "changed.zip").replace(wheel)
    expect_failure(dist, wheel.name, "LICENSE-wheel")


def test_failed_signing_preserves_previous_release(checkout, signing_key):
    version = tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]
    command = ["python", HELPER, "--package", "hamilton", version, "0", "--sign"]
    run(*command)

    def snapshot():
        return {p.name: p.read_bytes() for p in Path("dist").iterdir()}

    previous = snapshot()
    assert len(previous) == 9
    # Retry the same release without a signing key.
    with temporary_keyring():
        result = subprocess.run([*command, "--tag"], capture_output=True, text=True)
    assert result.returncode != 0
    assert "Could not sign" in result.stderr
    assert snapshot() == previous
    assert not git("tag")
