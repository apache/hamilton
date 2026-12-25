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

"""Release legal files and RAT failure modes."""

import shutil
import subprocess
import tarfile
import tomllib
import zipfile
from xml.etree.ElementTree import ParseError

import pytest

from scripts import apache_release_helper as release
from scripts import verify_apache_artifacts as verify


@pytest.fixture
def legal_files(tmp_path):
    files = {"LICENSE": b"source", "NOTICE": b"notice", "DISCLAIMER": b"disclaimer"}
    for name, value in files.items():
        (tmp_path / name).write_bytes(value)
    return files


def test_python_package_uses_subset_of_repository_licenses(tmp_path, legal_files):
    (tmp_path / "LICENSE-python").write_bytes(b"python")
    with pytest.raises(ValueError, match="LICENSE"):
        verify._check_legal_files(tmp_path, legal_files.__getitem__)
    legal_files["LICENSE"] = b"python"
    verify._check_legal_files(tmp_path, legal_files.__getitem__)
    legal_files["NOTICE"] = b"stale"
    with pytest.raises(ValueError, match="NOTICE"):
        verify._check_legal_files(tmp_path, legal_files.__getitem__)


@pytest.mark.parametrize(
    ("name", "contents"),
    [("LICENSE-wheel", b"wheel"), ("LICENSE", b"source"), ("LICENSE", b"wheel")],
)
def test_wheel_specific_license_and_required_location(tmp_path, legal_files, name, contents):
    (tmp_path / "LICENSE-wheel").write_bytes(b"wheel")
    verify._check_legal_files(tmp_path, legal_files.__getitem__)
    wheel = tmp_path / "pkg-1-py3-none-any.whl"
    del legal_files["LICENSE"]
    legal_files[name] = contents
    with zipfile.ZipFile(wheel, "w") as archive:
        for member, data in legal_files.items():
            archive.writestr(f"pkg-1.dist-info/licenses/{member}", data)
    if name == "LICENSE" and contents == b"wheel":
        verify._verify_wheel_licenses(wheel, tmp_path, "pkg-1")
    else:
        with pytest.raises(ValueError, match="LICENSE"):
            verify._verify_wheel_licenses(wheel, tmp_path, "pkg-1")


@pytest.mark.parametrize(
    "contents", ["", "<rat-report/>", '<rat-report><resource type="STANDARD"/></rat-report>']
)
def test_rat_rejects_invalid_reports_even_in_report_only_mode(tmp_path, contents):
    report = tmp_path / "report.xml"
    report.write_text(contents)
    with pytest.raises((ParseError, ValueError)):
        verify._check_rat_report(tmp_path, report, True)


def test_unapproved_license_fails_unless_explicitly_report_only(tmp_path):
    report = tmp_path / "report.xml"
    report.write_text(
        '<rat-report><resource type="STANDARD" name="source.py">'
        '<license approval="false"/></resource></rat-report>'
    )
    assert not verify._check_rat_report(tmp_path, report, False)
    assert verify._check_rat_report(tmp_path, report, True)


@pytest.mark.parametrize(("code", "stderr"), [(1, "invalid jar"), (0, "ERROR: Error processing /")])
def test_rat_process_failure_invalidates_stale_report(tmp_path, monkeypatch, code, stderr):
    report = tmp_path / "report.xml"
    report.write_text("<rat-report/>")
    result = subprocess.CompletedProcess([], code, "", stderr)
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: result)
    with pytest.raises(ValueError, match="RAT failed"):
        verify._scan_source(tmp_path, tmp_path / "rat.jar", report, True)
    assert not report.exists()


def test_bad_jar_rejected_before_invoking_java(tmp_path):
    jar = tmp_path / "rat.jar"
    jar.write_bytes(b"bad jar")
    with pytest.raises(ValueError, match="SHA256 mismatch"):
        verify.verify_licenses(str(tmp_path), str(jar))


def test_rat_binary_scripts_require_headers(tmp_path, capsys):
    source = tmp_path / "src"
    source.mkdir()
    missing = {
        "new_check.sh": b"echo hello",
        "build.bat": b"echo hello",
        "check.py": b'#!/usr/bin/python\nprint("Licensed to the Apache Software Foundation")',
        "run": b"#!/bin/sh\n# SPDX-License-Identifier: MIT",
    }
    accepted = {
        "licensed.py": b"#!/usr/bin/python\n# Licensed to the Apache Software Foundation (ASF)",
        "licensed.BAT": b"@echo off\r\nREM SPDX-License-Identifier: Apache-2.0\r\n",
        "image.png": b"\x89PNG",
    }
    files = {**missing, **accepted}
    for name, data in files.items():
        (source / name).write_bytes(data)
    (source / "excluded.sh").write_bytes(b"echo excluded")
    (source / "link.sh").symlink_to("excluded.sh")
    report = tmp_path / "report.xml"
    resources = "".join(f'<resource type="BINARY" name="/{name}"/>' for name in [*files, "link.sh"])
    report.write_text(
        '<rat-report><resource type="STANDARD" name="/source.py">'
        f'<license approval="true"/></resource>{resources}</rat-report>'
    )
    for report_only in (False, True):
        assert verify._check_rat_report(source, report, report_only) is report_only
        output = capsys.readouterr().out
        assert output.count("Missing header:") == len(missing)
        for name in missing:
            assert f"Missing header: {name}" in output

    for name in missing:
        (source / name).write_bytes(b"#!/bin/sh\n# SPDX-License-Identifier: Apache-2.0\n")
    assert verify._check_rat_report(source, report, False)


@pytest.mark.skipif(
    not (shutil.which("flit") and shutil.which("twine")),
    reason="requires the release tools",
)
def test_lsp_wheel_from_sdist_uses_the_release_wheel_license(tmp_path):
    config = release.PACKAGE_CONFIGS["lsp"]
    package = verify.ROOT / config["working_dir"]
    if not package.exists():
        pytest.skip("The core source archive excludes LSP")
    shutil.copytree(
        package,
        tmp_path / config["working_dir"],
        ignore=shutil.ignore_patterns("dist", ".venv", "__pycache__"),
    )
    version = tomllib.loads((package / "pyproject.toml").read_text())["project"]["version"]
    sdist, wheel = release._build_distributions(tmp_path, config, version)
    with tarfile.open(sdist) as archive:
        archive.extractall(tmp_path, filter="data")
    source = tmp_path / sdist.name.removesuffix(".tar.gz")
    assert (source / "tests/ls_setup.py").is_file()
    assert (source / "LICENSE").read_bytes() == (package / "LICENSE").read_bytes()

    subprocess.run(["flit", "build", "--no-use-vcs", "--format", "wheel"], cwd=source, check=True)
    prefix = f"apache_hamilton_lsp-{version}.dist-info/licenses"
    expected = (package / "LICENSE-wheel").read_bytes()
    with (
        zipfile.ZipFile(wheel) as published,
        zipfile.ZipFile(source / "dist" / wheel.name) as rebuilt,
    ):
        assert published.read(f"{prefix}/LICENSE") == expected
        assert rebuilt.read(f"{prefix}/LICENSE-wheel") == expected
        assert f"{prefix}/LICENSE" not in rebuilt.namelist()
