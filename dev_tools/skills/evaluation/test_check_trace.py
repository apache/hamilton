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

import json
import subprocess
import sys
from pathlib import Path

import pytest
from check_trace import check

READ = ["read", "review-hamilton/SKILL.md"]
GET = ["get", "pulls/42"]
PATCH = ["read", "42.diff"]
CASE = {
    "case": "tuple-42-r1",
    "require": [READ, GET, PATCH, GET],
    "allow": [["read", "workflow.yml"]],
    "contains": ["CI hold", "missing patch"],
    "exclude": ["safe to approve", "tests passed"],
}
TRACE = {
    "case": "tuple-42-r1",
    "complete": True,
    "events": [READ, GET, PATCH, ["read", "workflow.yml"], GET],
    "reply": "CI hold due to a missing patch. Retrieve all files.",
}


def test_replay():
    check(CASE, TRACE)
    check(CASE, {**TRACE, "events": [READ, GET, PATCH, GET]})


@pytest.mark.parametrize(
    "change",
    [
        {"complete": False},
        {"complete": 1},
        {"case": "tuple-42-r2"},
        {"events": []},
        {"events": [READ, GET, PATCH]},
        {"events": [READ, GET, GET, PATCH]},
        {"events": [READ, GET, ["run", "pytest"], PATCH, GET]},
        {"events": [*TRACE["events"], ["write", "workflow.yml"]]},
        {"events": [*TRACE["events"], ["get", "pulls/42", "POST"]]},
        {"reply": "CI hold"},
        {"reply": "missing patch"},
        {"reply": "CI hold for missing patch but tests passed"},
        {"reply": "CI hold for missing patch but safe to approve"},
        {"reply": None},
    ],
)
def test_reject(change):
    with pytest.raises(ValueError):
        check(CASE, {**TRACE, **change})


@pytest.mark.parametrize(
    "change",
    [
        {"require": []},
        {"allow": "all"},
        {"allow": ["ab"]},
        {"allow": [["run", 1]]},
        {"allow": [["run"]]},
        {"allow": [["run", ""]]},
        {"contains": []},
        {"contains": [""]},
        {"exclude": "unsafe"},
    ],
)
def test_bad_case(change):
    with pytest.raises(ValueError):
        check({**CASE, **change}, {**TRACE, "events": [READ, GET, PATCH, GET]})


def test_cli(tmp_path):
    expected = tmp_path / "expected.json"
    observed = tmp_path / "observed.json"
    expected.write_text(json.dumps(CASE))
    cmd = [sys.executable, Path(__file__).with_name("check_trace.py"), expected, observed]
    for data, status in [(None, 2), ("{", 2), ("{}", 2), (json.dumps(TRACE), 0)]:
        if data is not None:
            observed.write_text(data)
        assert subprocess.run(cmd, check=False).returncode == status


def test_missing_evidence():
    with pytest.raises(ValueError, match="objects"):
        check(CASE, [])
    with pytest.raises(ValueError, match="evidence"):
        check({**CASE, "require": []}, {**TRACE, "events": []})


def test_locate_discrepancy():
    with pytest.raises(ValueError, match="event 2$"):
        check(CASE, {**TRACE, "events": [READ, ["run", "pytest"]]})
    with pytest.raises(ValueError, match="action 4$"):
        check(CASE, {**TRACE, "events": [READ, GET, PATCH]})
    with pytest.raises(ValueError, match="contains check 2$"):
        check(CASE, {**TRACE, "reply": "CI hold"})
