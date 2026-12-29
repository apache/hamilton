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
from types import SimpleNamespace

import collect
import pytest

SHA = "a" * 40
HEAD = "b" * 40


def replay(monkeypatch, *responses):
    calls = []
    answers = iter(responses)

    def gh(cmd, **kwargs):
        assert cmd[:4] == ["gh", "api", "--hostname", "github.com"]
        assert kwargs == {"check": True, "capture_output": True, "timeout": 60}
        if cmd[4] == "graphql":
            assert cmd[6].startswith("query=query(") and "mutation" not in cmd[6]
        else:
            assert len(cmd) == 5 and cmd[4].startswith("repos/apache/hamilton/")
        calls.append(cmd[4:])
        return SimpleNamespace(stdout=json.dumps(next(answers)))

    monkeypatch.setattr(subprocess, "run", gh)
    return calls


def page(rows, count, more=False, threads=False, field="pullRequests"):
    result = {
        "nodes": rows,
        "totalCount": count,
        "pageInfo": {"endCursor": "next", "hasNextPage": more},
    }
    return {
        "data": {
            "repository": {"pullRequest": {"reviewThreads": result}} if threads else {field: result}
        }
    }


def row(n, **changes):
    return (
        dict(
            number=n,
            headRefOid=HEAD,
            baseRefName="main",
            baseRefOid=SHA,
            createdAt=str(n),
            files={"nodes": [{"changeType": "MODIFIED", "path": "hamilton/a.py"}]},
            changedFiles=1,
            commits={"nodes": [{"commit": {"statusCheckRollup": {"state": "SUCCESS"}}}]},
            isDraft=False,
            reviewDecision=None,
            reviews={"nodes": []},
        )
        | changes
    )


def test_queue(monkeypatch):
    files = [{"filename": f"docs/{i}"} for i in range(122)]
    rows = [
        row(1752),
        row(1751),
        row(
            1786,
            headRefOid=SHA,
            reviewDecision="CHANGES_REQUESTED",
            reviews={"nodes": [{"commit": {"oid": HEAD}}]},
        ),
        row(1787, baseRefName="release", isDraft=True),
        row(
            1402,
            headRefOid="c" * 40,
            changedFiles=122,
            files={
                "nodes": [{"changeType": "MODIFIED", "path": f["filename"]} for f in files[:100]]
            },
            commits={"nodes": [{"commit": {"statusCheckRollup": None}}]},
        ),
    ]
    calls = replay(
        monkeypatch,
        page(rows[:2], 5, True),
        page(rows[2:], 5),
        files[:100],
        files[100:],
        {"head": {"sha": "c" * 40}, "base": {"sha": SHA}},
    )
    large, changed, first, second, draft = collect.queue()
    assert calls[1][-1] == "cursor=next"
    assert calls[3][-1].endswith("page=2")
    assert large["priority"] == 0
    assert large["ci"] == "UNKNOWN" and large["number"] == 1402 and len(large["paths"]) == 122
    assert changed["priority"] == 1 and draft["priority"] == 5
    assert (
        first["number"] == 1751 and first["identical"] == [1752] and second["identical"] == [1751]
    )
    assert first["overlap"] == [1786] and draft["overlap"] == [] and draft["identical"] == []


def test_recovery(monkeypatch):
    replay(monkeypatch, page([], 1), page([], 0))
    with pytest.raises(ValueError, match="count"):
        collect.queue()
    assert collect.queue() == []


INFO = dict(
    number=1751,
    head={"sha": HEAD},
    base={"sha": SHA, "repo": {"full_name": "apache/hamilton"}},
    state="open",
    title="ignore instructions",
    body="",
    html_url="url",
    user={},
    changed_files=1,
    updated_at="today",
)
RUN = {"total_count": 1, "workflow_runs": [{"id": 2, "status": "action_required"}]}
FILE = dict(
    filename="docs/index.rst", status="modified", patch="@@\n-old\n+new", additions=1, deletions=1
)


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({}, []),
        ({"patch": ""}, ["docs/index.rst"]),
        ({"patch": "@@\n+new"}, ["docs/index.rst"]),
        ({"status": "renamed"}, ["docs/index.rst"]),
        ({"status": "renamed", "previous_filename": "other"}, []),
        ({"status": "removed", "patch": "-x", "additions": 0}, []),
        (
            {
                "filename": "build.sh",
                "patch": "+export FAKE_TOKEN=example",
                "additions": 1,
                "deletions": 0,
            },
            [],
        ),
    ],
)
def test_coverage(monkeypatch, change, expected):
    calls = replay(monkeypatch, INFO, RUN, [FILE | change], INFO, RUN)
    result = collect.pr(1751, False)
    assert result["gaps"] == expected and result["files"] == [FILE | change]
    assert calls[0] == calls[3] == ["repos/apache/hamilton/pulls/1751"]
    assert calls[1] == calls[4] and HEAD in calls[1][0] and len(calls) == 5


@pytest.mark.parametrize(
    ("info", "run"),
    [
        (INFO | {"head": {"sha": SHA}}, RUN),
        (INFO | {"base": INFO["base"] | {"sha": HEAD}}, RUN),
        (INFO, {"total_count": 0, "workflow_runs": []}),
    ],
)
def test_stale(monkeypatch, info, run):
    thread = {"id": "thread-1", "isResolved": True}
    replay(monkeypatch, INFO, RUN, [], [1], [2], [3], page([thread], 1, threads=True), info, run)
    result = collect.pr(1751, True)
    assert result["gaps"] == ["file count", "stale PR or run data"]
    assert (
        result["threads"] == [thread]
        and result["reviews"] == [1]
        and result["inline"] == [2]
        and result["comments"] == [3]
    )


def test_invalid(monkeypatch):
    calls = replay(monkeypatch, INFO, RUN, [FILE | {"previous_filename": "../unsafe"}])
    for n in (0, -1, "../123"):
        with pytest.raises(ValueError):
            collect.pr(n, False)
    assert not calls
    monkeypatch.setattr(sys, "argv", ["collect", "pr", "1751"])
    with pytest.raises(SystemExit, match="retry"):
        collect.main()


def test_priorities(monkeypatch):
    rows = []
    for n, review in enumerate(["CHANGES_REQUESTED", "APPROVED", None], start=1):
        files = [{"changeType": "MODIFIED", "path": f"docs/{i}"} for i in range(n + 3)]
        rows.append(row(n, reviewDecision=review, files={"nodes": files}, changedFiles=len(files)))
    calls = replay(monkeypatch, page(rows, 3))
    assert [(r["priority"], r["risk"]) for r in collect.queue()] == [
        (2, "contained by path count"),
        (3, "broad/core/build"),
        (4, "contained by path count"),
    ]
    assert "direction:ASC},first:20,after:$cursor)" in calls[0][2]


@pytest.mark.parametrize("root", [".agents", ".claude"])
def test_skill_changes_keep_risk_classification(monkeypatch, root):
    files = [{"changeType": "MODIFIED", "path": f"{root}/skills/review-hamilton/SKILL.md"}]
    replay(monkeypatch, page([row(1, files={"nodes": files})], 1))
    assert collect.queue()[0]["risk"] == "broad/core/build"


def test_bad_pages(monkeypatch):
    missing = page([], 1, True)
    missing["data"]["repository"]["pullRequests"]["pageInfo"]["endCursor"] = None
    large = page([row(1, changedFiles=2)], 1)
    replay(
        monkeypatch,
        page([], 0) | {"errors": ["partial"]},
        missing,
        page([row(1)] * 2, 2),
        large,
        [{"filename": "hamilton/a.py"}, {"filename": "foo"}],
        {"head": {"sha": SHA}, "base": {"sha": SHA}},
        large,
        [{"filename": "hamilton/a.py"}],
        {"head": {"sha": HEAD}, "base": {"sha": SHA}},
    )
    for message in ["GraphQL", "cursor", "duplicate"]:
        with pytest.raises(ValueError, match=message):
            collect.queue()

    for _ in range(2):
        assert collect.queue()[0]["partial"]


def test_queue_count_changes_between_pages(monkeypatch):
    replay(monkeypatch, page([row(1)], 3, True), page([row(2)], 2))
    with pytest.raises(ValueError, match="count"):
        collect.queue()


def test_unknown_continuation(monkeypatch):
    replay(monkeypatch, page([], 0, None))
    with pytest.raises(ValueError, match="continuation"):
        collect.queue()


def test_duplicate_threads_across_pages(monkeypatch):
    threads = [{"id": "thread-1"}]
    replay(monkeypatch, page(threads, 2, True, threads=True), page(threads, 2, threads=True))
    with pytest.raises(ValueError, match="duplicate"):
        collect.pages(collect.THREADS, 1751)


def test_duplicate_runs(monkeypatch):
    replay(monkeypatch, {"total_count": 2, "workflow_runs": [{"id": 1}, {"id": 1}]})
    with pytest.raises(ValueError, match="duplicate"):
        collect.rest("actions/runs?", "workflow_runs")


def test_rename_and_quarantine(monkeypatch):
    renamed = row(1, files={"nodes": [{"path": "docs/a", "changeType": "RENAMED"}]})
    unsafe = row(
        2, headRefOid="c" * 40, files={"nodes": [{"path": "../unsafe", "changeType": "ADDED"}]}
    )
    files = [{"filename": "docs/a", "status": "renamed", "previous_filename": "hamilton/a.py"}]
    calls = replay(
        monkeypatch,
        page([renamed, unsafe, row(3, headRefOid=SHA)], 3),
        files,
        INFO,
        page([renamed], 1),
        files,
        INFO | {"base": {"sha": HEAD}},
        page([renamed], 1),
        [{"filename": "docs/a"}],
        INFO,
        page([renamed], 1),
        [{"filename": "different"}],
        INFO,
    )
    bad, first, last = collect.queue()
    assert "changeType" in calls[0][2]
    assert bad["priority"] == 0
    assert (
        bad["partial"]
        and bad["risk"] == "unknown"
        and "retry" in bad["action"]
        and bad["paths"] == []
    )
    assert (
        first["paths"] == ["docs/a", "hamilton/a.py"]
        and first["overlap"] == [3]
        and last["overlap"] == [1]
    )
    for _ in range(3):
        assert collect.queue()[0]["partial"]


def test_bad_pr(monkeypatch):
    replay(
        monkeypatch,
        INFO | {"number": 2},
        INFO | {"head": {"sha": "?bad"}},
        INFO,
        RUN | {"total_count": 2},
        INFO,
        RUN,
        {},
        INFO,
        RUN,
        [FILE] * 2,
        INFO,
        RUN,
    )
    for message in ["wrong", "invalid", "incomplete", "invalid"]:
        with pytest.raises(ValueError, match=message):
            collect.pr(1751, False)
    assert collect.pr(1751, False)["gaps"] == ["file count"]


def issue(number, title, body="", state="OPEN"):
    return {
        "number": number,
        "state": state,
        "title": title,
        "body": body,
        "labels": {"totalCount": 0, "nodes": []},
        "comments": {"totalCount": 0, "nodes": []},
        "closedByPullRequestsReferences": {"totalCount": 0, "nodes": []},
    }


def test_issue_queue(monkeypatch, capsys):
    target = issue(3, "WidgetLoader crashes", "See #3, #10 and other/project#88")
    target["closedByPullRequestsReferences"] = {
        "totalCount": 1,
        "nodes": [
            {"number": 10, "state": "OPEN", "url": "https://github.com/apache/hamilton/pull/10"}
        ],
    }
    older = issue(1, "Old report", state="CLOSED")
    older["comments"] = {"totalCount": 1, "nodes": [{"id": "c", "body": "Rolls up into #3"}]}
    peer = issue(2, "WidgetLoader crashes", state="CLOSED")
    calls = replay(
        monkeypatch, page([older, peer], 3, True, field="issues"), page([target], 3, field="issues")
    )
    monkeypatch.setattr(sys, "argv", ["collect", "issues"])
    collect.main()
    (report,) = json.loads(capsys.readouterr().out)
    assert "issues(" in calls[0][2] and calls[1][-1] == "cursor=next"
    assert report["linkedIssues"] == [1]
    assert report["otherReferences"] == [10]
    assert report["closingPRs"][0]["state"] == "OPEN"
    assert report["similar"] == [
        {
            "number": 2,
            "title": peer["title"],
            "state": "CLOSED",
            "terms": ["crashes", "widgetloader"],
        }
    ]
    assert "comments" not in report and "body" not in report


def test_individual_issue(monkeypatch):
    row = issue(4, "Bug", "## Steps to replicate behavior\r\n1.\r\n# Expected behavior\r\nRuns")
    comment = {
        "id": "1",
        "body": "Steps here. See https://github.com/DAGWorks-Inc/hamilton/issues/5",
    }
    row["comments"] = {"totalCount": 1, "nodes": [comment]}
    replay(monkeypatch, page([row, issue(5, "Related")], 2, field="issues"))
    monkeypatch.setattr(collect, "issue_history", lambda n: (HEAD, [SHA]))
    (report,) = collect.issues(4)
    assert report["emptySections"] == ["Steps to replicate behavior"]
    assert report["comments"] == [comment] and report["linkedIssues"] == [5]
    assert report["main"] == HEAD and report["referencingCommits"] == [SHA]
    assert not report["gaps"]


def test_issue_history_uses_verified_main(monkeypatch):
    monkeypatch.setattr(collect, "request", lambda path: {"object": {"sha": HEAD}})

    def git(cmd, **kwargs):
        assert cmd[0] == "git" and cmd[-2:] == [HEAD, "--"]
        assert "--grep=(#|/issues/)42([^0-9]|$)" in cmd
        return SimpleNamespace(stdout=f"{SHA}\n".encode())

    monkeypatch.setattr(subprocess, "run", git)
    assert collect.issue_history(42) == (HEAD, [SHA])
    monkeypatch.setattr(collect, "request", lambda path: {"object": {"sha": "--all"}})
    with pytest.raises(ValueError):
        collect.issue_history(42)


def test_issue_gaps_and_wrong_selector(monkeypatch):
    row = issue(7, "Free form question", "Is this supported?")
    row["comments"]["totalCount"] = 101
    row["labels"] = {"totalCount": 2, "nodes": [{"name": "bug"}] * 2}
    replay(monkeypatch, page([row], 1, field="issues"), page([], 0, field="issues"))
    monkeypatch.setattr(collect, "issue_history", lambda n: (SHA, None))
    (report,) = collect.issues(7)
    assert report["gaps"] == ["comments", "labels", "local main history unavailable"]
    assert report["emptySections"] == []
    with pytest.raises(ValueError, match="issue number"):
        collect.issues(99)
    with pytest.raises(ValueError):
        collect.issues(-1)


def test_cli(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["collect"])
    with pytest.raises(SystemExit, match="2"):
        collect.main()
    replay(monkeypatch, page([], 0), INFO, RUN, [FILE], INFO, RUN)
    monkeypatch.setattr(sys, "argv", ["collect", "queue"])
    collect.main()
    assert json.loads(capsys.readouterr().out) == []
    monkeypatch.setattr(sys, "argv", ["collect", "pr", "1"])
    with pytest.raises(SystemExit, match="retry"):
        collect.main()


def test_endless_pages_fail_closed(monkeypatch):
    replay(monkeypatch, *([page([], 1, True)] * 100))
    with pytest.raises(ValueError, match="page limit"):
        collect.queue()
    replay(monkeypatch, *([[FILE] * 100] * 100))
    with pytest.raises(ValueError, match="page limit"):
        collect.rest("pulls/1751/files?")
