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

import pathlib
from importlib.metadata import version as pkg_version

import pytest

from hamilton import dataflows


def _requirements_path(tmp_path: pathlib.Path, content: str) -> str:
    """Writes a requirements.txt for a fake official dataflow and points the module at it."""
    target = tmp_path / "v1" / "demo"
    target.mkdir(parents=True)
    (target / "requirements.txt").write_text(content)
    return str(tmp_path / "{commit_ish}" / "{dataflow}")


def _installed(name: str) -> str:
    return pkg_version(name)


@pytest.fixture
def dataflow_with_requirements(tmp_path, monkeypatch):
    def _set(content: str):
        monkeypatch.setattr(dataflows, "OFFICIAL_PATH", _requirements_path(tmp_path, content))
        return dataflows.are_py_dependencies_satisfied("demo", version="v1")

    return _set


def test_comments_and_blank_lines_are_ignored(dataflow_with_requirements):
    assert dataflow_with_requirements("# just a comment\n\n   \n# pandas==1.0.0\n")


def test_unpinned_installed_requirement_is_satisfied(dataflow_with_requirements):
    assert dataflow_with_requirements("pandas\n")


def test_pinned_to_the_installed_version_is_satisfied(dataflow_with_requirements):
    # Regression: the previous parsing kept the specifier in the package name, so every
    # pinned requirement was reported as missing even when it was installed.
    assert dataflow_with_requirements(f"pandas=={_installed('pandas')}\n")


def test_pinned_to_another_version_is_not_satisfied(dataflow_with_requirements):
    assert not dataflow_with_requirements("pandas==1.0.0\n")


def test_lower_bound_satisfied_by_installed_version(dataflow_with_requirements):
    assert dataflow_with_requirements("pandas>=1.0\n")


def test_lower_bound_above_installed_version_is_not_satisfied(dataflow_with_requirements):
    assert not dataflow_with_requirements("pandas>=9999\n")


def test_missing_package_is_not_satisfied(dataflow_with_requirements):
    assert not dataflow_with_requirements("this-package-does-not-exist-hamilton-test\n")


def test_environment_marker_that_does_not_apply_is_skipped(dataflow_with_requirements):
    assert dataflow_with_requirements("no-such-package-hamilton-test; python_version<'3'\n")


def test_inline_comment_is_stripped_before_checking(dataflow_with_requirements):
    assert dataflow_with_requirements(f"pandas=={_installed('pandas')}  # pinned for the demo\n")


def test_pip_options_and_urls_are_skipped(dataflow_with_requirements):
    assert dataflow_with_requirements("-r base.txt\n--index-url https://example.com/simple\n")
