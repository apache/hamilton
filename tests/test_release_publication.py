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

import hashlib
import io
import json
import shutil
import subprocess
import tarfile

import pytest

from scripts import apache_release_helper, verify_apache_artifacts
from scripts import release_publication as publication

PACKAGE = "apache-hamilton-ui"
VERSION = "1.2.3"
SOURCE, SDIST, WHEEL = publication.artifact_names(PACKAGE, VERSION)
STATUS = "[GNUPG:] VALIDSIG ABCD 2026-01-01"


@pytest.fixture
def tree(tmp_path):
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    for name in [SOURCE, SDIST, WHEEL]:
        (candidate / name).write_text(name)
        (candidate / f"{name}.asc").write_text("signature")
        (candidate / f"{name}.sha512").write_text(hashlib.sha512(name.encode()).hexdigest())
    return candidate


def test_exact_artifacts(tree, monkeypatch):
    calls = []

    def verify(command, **kwargs):
        calls.append(command)
        return STATUS

    monkeypatch.setattr(subprocess, "check_output", verify)
    record = publication.manifest(tree, PACKAGE, VERSION)
    assert len(calls) == 3
    assert set(record["files"]) == {
        "apache-hamilton-ui-1.2.3-incubating-src.tar.gz",
        "apache_hamilton_ui-1.2.3.tar.gz",
        "apache_hamilton_ui-1.2.3-py3-none-any.whl",
    }
    (tree / "old.whl").touch()
    with pytest.raises(ValueError, match="Unexpected"):
        publication.manifest(tree, PACKAGE, VERSION)


def test_modified_source(tree):
    (tree / SOURCE).write_text("changed")
    with pytest.raises(ValueError, match="SHA512"):
        publication.manifest(tree, PACKAGE, VERSION)


def test_mixed_signers(tree, monkeypatch):
    statuses = iter([STATUS, STATUS, STATUS.replace("ABCD", "EF12")])
    monkeypatch.setattr(subprocess, "check_output", lambda *args, **kwargs: next(statuses))
    with pytest.raises(ValueError, match="common signer"):
        publication.manifest(tree, PACKAGE, VERSION)


def test_revoked_signer(tree, monkeypatch):
    status = "[GNUPG:] REVKEYSIG ABCD signer\n" + STATUS
    monkeypatch.setattr(subprocess, "check_output", lambda *args, **kwargs: status)
    with pytest.raises(ValueError, match="revoked"):
        publication.manifest(tree, PACKAGE, VERSION)
    assert not verify_apache_artifacts._verify_artifact_signature(
        tree / SOURCE, tree / f"{SOURCE}.asc"
    )


@pytest.mark.parametrize("changed", [SDIST, WHEEL])
def test_pypi_downloads_and_redirect(tree, monkeypatch, changed):
    monkeypatch.setattr(subprocess, "check_output", lambda *args, **kwargs: STATUS)
    record = publication.manifest(tree, PACKAGE, VERSION)
    base = "https://files.pythonhosted.org/"
    actual = {"urls": [{"filename": n, "url": base + n} for n in [SDIST, WHEEL]]}
    redirect = {"urls": [{}], "info": {"requires_dist": [f"{PACKAGE}=={VERSION}"]}}
    packages = {PACKAGE: actual, "sf-hamilton-ui": redirect}
    monkeypatch.setattr(publication, "pypi", lambda package, version: packages[package])
    monkeypatch.setattr(
        publication, "urlopen", lambda url, timeout: io.BytesIO(url.removeprefix(base).encode())
    )
    publication.verify_pypi(record)
    redirect["info"]["requires_dist"] = [f"{PACKAGE}==0.0.1"]
    with pytest.raises(ValueError, match="redirect"):
        publication.verify_pypi(record)
    redirect["info"]["requires_dist"] = [f"{PACKAGE}=={VERSION}"]
    next(item for item in actual["urls"] if item["filename"] == changed)["url"] += "-changed"
    with pytest.raises(ValueError, match="differs") as error:
        publication.verify_pypi(record)
    assert changed in str(error.value)


def test_source_must_match_tag(tree, monkeypatch):
    monkeypatch.setattr(subprocess, "check_output", lambda *args, **kwargs: "abc123")
    with tarfile.open(tree / SOURCE, "w:gz", pax_headers={"comment": "other"}) as tar:
        tar.add(tree / SDIST, arcname=SDIST)
    with pytest.raises(ValueError, match="does not match"):
        publication.check_tag(tree / SOURCE, "tag")


@pytest.fixture
def staged(tmp_path, tree, monkeypatch):
    if not all(shutil.which(tool) for tool in ("svn", "svnmucc", "svnadmin")):
        pytest.skip("requires local SVN tools")
    repo = tmp_path / "svn"
    subprocess.run(["svnadmin", "create", repo], check=True)
    parent = f"incubator/hamilton/{PACKAGE}"
    destination = f"{repo.as_uri()}/release/{parent}"
    dev = f"{repo.as_uri()}/dev/incubator"
    subprocess.run(
        ["svn", "mkdir", "--parents", "-m", "prepare", destination, f"{dev}/hamilton/{PACKAGE}"],
        check=True,
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(apache_release_helper, "SVN_DEV", dev)
    source, revision = apache_release_helper.svn_upload(
        PACKAGE, VERSION, "1", [str(path) for path in tree.iterdir()], "tester"
    )
    assert revision == "2"
    monkeypatch.setattr(publication, "SVN", repo.as_uri())
    monkeypatch.setattr(publication, "manifest", lambda *args: {})
    monkeypatch.setattr(publication, "check_tag", lambda *args: "abc123")
    return source, revision, destination


def test_atomic_promotion(tmp_path, tree, staged, monkeypatch, capsys):
    source, revision, destination = staged
    apache_release_helper.generate_email_template(PACKAGE, VERSION, "1", source, revision)
    assert f"{source}@{revision}" in capsys.readouterr().out
    publication.promote(PACKAGE, VERSION, "1", revision, dry_run=True)
    assert subprocess.check_output(["svn", "list", destination]) == b""

    def replace_wheel(data):
        replacement = tmp_path / "replacement"
        replacement.write_bytes(data)
        subprocess.run(
            ["svnmucc", "-m", "replace", "put", replacement, f"{source}/{WHEEL}"], check=True
        )

    replace_wheel(b"after voting")

    def confirm(prompt):
        replace_wheel(b"after verification")
        return "yes"

    monkeypatch.setattr("builtins.input", confirm)
    publication.promote(PACKAGE, VERSION, "1", revision, dry_run=False)
    output = tmp_path / "release-dist" / PACKAGE / VERSION
    assert json.loads(output.with_name(f"{VERSION}.json").read_text())["revision"] == revision
    assert (output / WHEEL).read_bytes() == (tree / WHEEL).read_bytes()
    assert (
        subprocess.check_output(["svn", "cat", f"{destination}/{VERSION}/{WHEEL}"])
        == (tree / WHEEL).read_bytes()
    )
    published = subprocess.check_output(["svn", "list", f"{destination}/{VERSION}"], text=True)
    assert set(published.splitlines()) == {p.name for p in tree.iterdir()}


def test_cancel_promotion(staged, monkeypatch):
    _, revision, destination = staged
    monkeypatch.setattr("builtins.input", lambda prompt: "no")
    with pytest.raises(SystemExit, match="cancelled"):
        publication.promote(PACKAGE, VERSION, "1", revision, dry_run=False)
    assert subprocess.check_output(["svn", "list", destination]) == b""


def test_blocked_export_parent(tmp_path, staged, monkeypatch):
    _, revision, destination = staged
    (tmp_path / "release-dist").touch()
    monkeypatch.setattr("builtins.input", lambda prompt: "yes")
    with pytest.raises(OSError):
        publication.promote(PACKAGE, VERSION, "1", revision, dry_run=False)
    assert subprocess.check_output(["svn", "list", destination]) == b""


def test_recover_export(tmp_path, staged, monkeypatch):
    _, revision, destination = staged
    monkeypatch.setattr("builtins.input", lambda prompt: "yes")

    def fail(*args):
        raise OSError("cannot rename")

    monkeypatch.setattr(type(tmp_path), "rename", fail)
    with pytest.raises(RuntimeError, match="published") as error:
        publication.promote(PACKAGE, VERSION, "1", revision, dry_run=False)
    assert f"{destination}/{VERSION}" in str(error.value)
    (receipt,) = (tmp_path / "release-dist").rglob(f"{VERSION}.json")
    assert str(receipt.parent.relative_to(tmp_path)) in str(error.value)
    assert (receipt.parent / VERSION / WHEEL).is_file()
