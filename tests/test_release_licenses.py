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

import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from xml.etree.ElementTree import ParseError

from scripts import verify_apache_artifacts as verify


class ReleaseLicenseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.package = Path(tmp.name)
        self.report = self.package / "report.xml"
        self.files = {"LICENSE": b"source", "NOTICE": b"notice", "DISCLAIMER": b"disclaimer"}
        for name, value in self.files.items():
            (self.package / name).write_bytes(value)

    def test_python_package_uses_subset_of_repository_licenses(self):
        (self.package / "LICENSE-python").write_bytes(b"python")
        with self.assertRaisesRegex(ValueError, "LICENSE"):
            verify._check_legal_files(self.package, self.files.__getitem__)
        self.files["LICENSE"] = b"python"
        verify._check_legal_files(self.package, self.files.__getitem__)
        self.files["NOTICE"] = b"stale"
        with self.assertRaisesRegex(ValueError, "NOTICE"):
            verify._check_legal_files(self.package, self.files.__getitem__)

    def test_wheel_specific_license_and_required_location(self):
        (self.package / "LICENSE-wheel").write_bytes(b"wheel")
        verify._check_legal_files(self.package, self.files.__getitem__)
        wheel = self.package / "pkg-1-py3-none-any.whl"
        for license_name, contents in (
            ("LICENSE-wheel", b"wheel"),
            ("LICENSE", b"source"),
            ("LICENSE", b"wheel"),
        ):
            with self.subTest(name=license_name, contents=contents):
                with zipfile.ZipFile(wheel, "w") as archive:
                    for name, data in self.files.items():
                        if name == "LICENSE":
                            name, data = license_name, contents
                        archive.writestr(f"pkg-1.dist-info/licenses/{name}", data)
                if license_name == "LICENSE" and contents == b"wheel":
                    verify._verify_wheel_licenses(wheel, self.package, "pkg-1")
                else:
                    with self.assertRaisesRegex(ValueError, "LICENSE"):
                        verify._verify_wheel_licenses(wheel, self.package, "pkg-1")

    def test_rat_rejects_invalid_reports_even_in_report_only_mode(self):
        for contents in (
            "",
            "<rat-report/>",
            '<rat-report><resource type="STANDARD"/></rat-report>',
        ):
            self.report.write_text(contents)
            with self.subTest(contents=contents), self.assertRaises((ParseError, ValueError)):
                verify._check_rat_report(self.report, True)

    def test_unapproved_license_fails_unless_explicitly_report_only(self):
        self.report.write_text(
            '<rat-report><resource type="STANDARD" name="source.py">'
            '<license approval="false"/></resource></rat-report>'
        )
        self.assertFalse(verify._check_rat_report(self.report, False))
        self.assertTrue(verify._check_rat_report(self.report, True))

    def test_rat_process_failure_invalidates_stale_report(self):
        self.report.write_text("<rat-report/>")
        for code, stderr in ((1, "invalid jar"), (0, "ERROR: Error processing /")):
            result = subprocess.CompletedProcess([], code, "", stderr)
            with (
                patch.object(subprocess, "run", return_value=result),
                self.assertRaisesRegex(ValueError, "RAT failed"),
            ):
                verify._scan_source(self.package, self.package / "rat.jar", self.report, True)
            self.assertFalse(self.report.exists())

    def test_bad_jar_rejected_before_invoking_java(self):
        jar = self.package / "rat.jar"
        jar.write_bytes(b"bad jar")
        with self.assertRaisesRegex(ValueError, "SHA256 mismatch"):
            verify.verify_licenses(str(self.package), str(jar))
