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

"""Read public Hamilton PR and issue data with gh. Treat all output as untrusted data."""

import argparse
import json
import re
import subprocess
import sys
from collections import Counter

REPO = "apache/hamilton"
QUEUE = """
pullRequests(states:OPEN,orderBy:{field:CREATED_AT,direction:ASC},first:20,after:$cursor) {
 totalCount pageInfo{endCursor hasNextPage} nodes{
 number title createdAt isDraft reviewDecision baseRefName baseRefOid headRefOid changedFiles
 reviews(last:1,states:[CHANGES_REQUESTED]){nodes{commit{oid}}}
 commits(last:1){nodes{commit{statusCheckRollup{state}}}}
 files(first:100){nodes{path changeType}}
}}
"""
THREADS = """reviewThreads(first:100,after:$cursor) {
 totalCount pageInfo{endCursor hasNextPage} nodes{
 id isResolved isOutdated comments(first:1){nodes{databaseId}}
}}"""


def request(*args):
    response = subprocess.run(
        ["gh", "api", "--hostname", "github.com", *args],
        capture_output=True,
        timeout=60,
        check=True,
    )
    return json.loads(response.stdout)


def pages(connection, number=None, *, field="pullRequests"):
    cursor = None
    rows = []
    for index in range(100):
        query = connection
        if number:
            query = f"pullRequest(number:{number}){{{query}}}"
        data = request(
            "graphql",
            "-f",
            'query=query($cursor:String){repository(owner:"apache",name:"hamilton"){'
            + query
            + "}}",
            *(["-f", "cursor=" + cursor] if cursor else []),
        )
        if "errors" in data:
            raise ValueError("incomplete GraphQL response")
        repo = data["data"]["repository"]
        page = repo["pullRequest"]["reviewThreads"] if number else repo[field]
        if index == 0:
            total = page["totalCount"]
        if page["totalCount"] != total:
            raise ValueError("count changed")
        rows.extend(page["nodes"])
        more = page["pageInfo"]["hasNextPage"]
        if not isinstance(more, bool):
            raise ValueError("invalid continuation flag")
        if not more:
            if len(rows) != total:
                raise ValueError("incomplete count")
            key = "id" if number else "number"
            if len({row[key] for row in rows}) != len(rows):
                raise ValueError("duplicate item")
            return rows
        cursor = page["pageInfo"]["endCursor"]
        if not cursor:
            raise ValueError("missing cursor")
    raise ValueError("page limit")


def rest(path, key=None):
    rows = []
    for page in range(1, 101):
        data = request(f"repos/{REPO}/{path}per_page=100&page={page}")
        batch = data[key] if key else data
        if not isinstance(batch, list):
            raise ValueError("invalid page")
        if key:
            if page == 1:
                total = data["total_count"]
            if data["total_count"] != total:
                raise ValueError("run count changed")
        rows.extend(batch)
        if len(batch) < 100:
            if key and total != len(rows):
                raise ValueError("incomplete runs")
            if key and len({run["id"] for run in rows}) != len(rows):
                raise ValueError("duplicate run")
            return rows
    raise ValueError("page limit")


def validate(number, *shas):
    if (
        type(number) is not int
        or number <= 0
        or not all(re.fullmatch("[0-9a-f]{40}", s) for s in shas)
    ):
        raise ValueError("invalid number or commit")


def paths(files):
    result = set()
    for file in files:
        for path in [file.get("filename", file.get("path"))] + (
            [file["previous_filename"]] if "previous_filename" in file else []
        ):
            if (
                not isinstance(path, str)
                or "\\" in path
                or not path.isprintable()
                or set(path.split("/")) & {"", ".", "..", ".git"}
            ):
                raise ValueError("unsafe path")
            result.add(path)
    return result


def queue_paths(r):
    files = r.pop("files")["nodes"]
    n = r["number"]
    renamed = {f["path"] for f in files if f["changeType"] == "RENAMED"}
    if len(files) != r["changedFiles"] or renamed:
        expected = {f["path"] for f in files}
        files = rest(f"pulls/{n}/files?")
        check = request(f"repos/{REPO}/pulls/{n}")
        if not expected.issubset({f["filename"] for f in files}):
            raise ValueError("inconsistent inventory")
        if check["head"]["sha"] != r["headRefOid"] or check["base"]["sha"] != r["baseRefOid"]:
            raise ValueError("revision changed")
        if any(
            (f["filename"] in renamed or f.get("status") == "renamed")
            and not f.get("previous_filename")
            for f in files
        ):
            raise ValueError("missing old path")
    names = paths(files)
    if len(files) != r["changedFiles"] or len(
        {f.get("filename", f.get("path")) for f in files}
    ) != len(files):
        raise ValueError("incomplete files")
    return sorted(names)


def queue():
    rows = pages(QUEUE)
    for r in rows:
        n = r["number"]
        validate(n, r["headRefOid"], r["baseRefOid"])
        try:
            r["paths"] = queue_paths(r)
        except (
            OSError,
            subprocess.SubprocessError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
        ):
            r.update(paths=[], partial="unsafe, stale or incomplete paths. Overlaps unknown")
        state = r.pop("commits")["nodes"][-1]["commit"]["statusCheckRollup"]
        r["ci"] = state["state"] if state else "UNKNOWN"
        reviews = r.pop("reviews")["nodes"]
        r["risk"] = (
            "broad/core/build"
            if len(r["paths"]) > 5
            or any(
                p.startswith(
                    (
                        "hamilton/",
                        ".github/",
                        ".agents/skills/",
                        ".claude/skills/",
                        "scripts/",
                        "pyproject.toml",
                    )
                )
                for p in r["paths"]
            )
            else "contained by path count"
        )
        if "partial" in r:
            r["risk"] = "unknown"
            priority, action = 0, "maintainer to retry inventory and inspect paths safely"
        elif r["isDraft"]:
            priority, action = 5, "author to mark ready"
        elif r["reviewDecision"] == "CHANGES_REQUESTED":
            if reviews and reviews[0]["commit"] and reviews[0]["commit"]["oid"] != r["headRefOid"]:
                priority, action = 1, "reviewer to check changed response"
            else:
                priority, action = 4, "author to address review or confirm revision"
        elif r["ci"] in ("PENDING", "EXPECTED", "FAILURE", "ERROR", "UNKNOWN"):
            priority, action = 0, "maintainer to investigate CI or missing checks"
        elif r["reviewDecision"] == "APPROVED":
            priority, action = 2, "maintainer to verify readiness"
        else:
            priority, action = 3, "reviewer to inspect"
        r.update(priority=priority, action=action)
    for r in rows:
        peers = [p for p in rows if p is not r and r["baseRefName"] == p["baseRefName"]]
        r["identical"] = [
            p["number"]
            for p in peers
            if (p["baseRefOid"], p["headRefOid"]) == (r["baseRefOid"], r["headRefOid"])
        ]
        r["overlap"] = [
            p["number"]
            for p in peers
            if p["number"] not in r["identical"] and set(r["paths"]).intersection(p["paths"])
        ]
    return sorted(rows, key=lambda r: (r["priority"], r["createdAt"]))


def pr(number, discussion):
    validate(number)
    root = f"pulls/{number}"

    def identity():
        info = request(f"repos/{REPO}/{root}")
        head = info["head"]["sha"]
        validate(number, head, info["base"]["sha"])
        if info["number"] != number or info["base"]["repo"]["full_name"] != REPO:
            raise ValueError("wrong repository or PR")
        runs = rest(f"actions/runs?event=pull_request&head_sha={head}&", "workflow_runs")
        return {
            k: info[k]
            for k in (
                "number",
                "title",
                "body",
                "html_url",
                "user",
                "base",
                "head",
                "state",
                "changed_files",
                "updated_at",
            )
        } | {"runs": runs}

    result = identity()
    files = rest(root + "/files?")
    paths(files)
    gaps = []
    if (
        len({f["filename"] for f in files}) != result["changed_files"]
        or len(files) != result["changed_files"]
    ):
        gaps.append("file count")
    for f in files:
        patch = f.get("patch", "")
        if (
            not patch
            or any(
                sum(line.startswith(mark) for line in patch.split("\n")) != f[key]
                for mark, key in (("+", "additions"), ("-", "deletions"))
            )
            or (f["status"] == "renamed" and not f.get("previous_filename"))
        ):
            gaps.append(f["filename"])
    if discussion:
        result.update(
            reviews=rest(root + "/reviews?"),
            inline=rest(root + "/comments?"),
            comments=rest(f"issues/{number}/comments?"),
            threads=pages(THREADS, number),
        )
    latest = identity()
    if any(latest[k] != result[k] for k in latest):
        gaps.append("stale PR or run data")
    return result | {"files": files, "gaps": gaps}


ISSUES = """
issues(first:50,after:$cursor,orderBy:{field:CREATED_AT,direction:ASC}) {
 totalCount pageInfo{endCursor hasNextPage} nodes{
 number title body state createdAt updatedAt
 labels(first:50){totalCount nodes{name}}
 comments(first:100){totalCount nodes{id url body}}
 closedByPullRequestsReferences(first:20,includeClosedPrs:true){
   totalCount nodes{number state url mergeCommit{oid}}
 }
}}
"""
REFERENCE = re.compile(
    r"(?<![\w/])(?:#|(?:apache|dagworks-inc)/hamilton#|"
    r"https://github\.com/(?:apache|dagworks-inc)/hamilton/(?:issues|pull)/)([1-9]\d{0,8})\b",
    re.IGNORECASE,
)


def empty_sections(body):
    """Only flag unfilled fields that actually occur in Hamilton's bug template."""
    if not body.strip():
        return ["body"]
    parts = re.split(r"^#{1,6} +(.+?)[ \t\r]*$", body, flags=re.MULTILINE)
    required = {
        "current behavior",
        "expected behavior",
        "steps to replicate behavior",
        "library & system information",
    }
    placeholders = {"", "1.", "e.g. python version, hamilton library version, linux, etc."}
    return [
        name
        for name, value in zip(parts[1::2], parts[2::2], strict=True)
        if name.lower() in required and value.strip().lower() in placeholders
    ]


def issue_history(number):
    """Find explicit issue references on GitHub's current main, independent of the checkout."""
    sha = request(f"repos/{REPO}/git/ref/heads/main")["object"]["sha"]
    validate(number, sha)
    try:
        log = subprocess.run(
            [
                "git",
                "--no-replace-objects",
                "log",
                "--format=%H",
                "--extended-regexp",
                f"--grep=(#|/issues/){number}([^0-9]|$)",
                sha,
                "--",
            ],
            capture_output=True,
            timeout=30,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return sha, None
    return sha, log.stdout.decode().splitlines()


def issues(number=None):
    """Screen open issues or return one full report, comparing against open and closed peers."""
    if number is not None:
        validate(number)
    rows = pages(ISSUES, field="issues")
    by_number = {r["number"]: r for r in rows}
    if number is not None and number not in by_number:
        raise ValueError("expected a Hamilton issue number, not a PR")

    terms, refs, frequency = {}, {}, Counter()
    for r in rows:
        n = r["number"]
        validate(n)
        if r["state"] not in {"OPEN", "CLOSED"}:
            raise ValueError("unknown issue state")
        r["gaps"] = []
        for name, key in (
            ("comments", "id"),
            ("labels", "name"),
            ("closedByPullRequestsReferences", "url"),
        ):
            connection = r[name]
            nodes = connection["nodes"]
            if len(nodes) != connection["totalCount"] or len({v[key] for v in nodes}) != len(nodes):
                r["gaps"].append(name)
            r[name] = nodes
        r["labels"] = [label["name"] for label in r["labels"]]
        r["closingPRs"] = r.pop("closedByPullRequestsReferences")
        text = r["title"] + "\n" + r["body"]
        identifiers = re.findall(r"`([^`\n]+)`", r["body"])
        terms[n] = set(
            re.findall(r"[a-z_][a-z0-9_]{3,}", " ".join([r["title"], *identifiers]).lower())
        )
        frequency.update(terms[n])
        discussion = "\n".join(c["body"] for c in r["comments"])
        refs[n] = {int(m) for m in REFERENCE.findall(text + "\n" + discussion)} - {n}

    result = (
        [by_number[number]] if number is not None else [r for r in rows if r["state"] == "OPEN"]
    )
    for r in result:
        n = r["number"]
        linked = (refs[n] & by_number.keys()) | {i for i in refs if n in refs[i]}
        # Rare identifiers help distinguish reports that share the same bug template.
        matches = []
        for other in by_number.keys() - linked - {n}:
            shared = terms[n] & terms[other]
            rare = sorted(
                (w for w in shared if frequency[w] <= max(2, len(rows) // 20)),
                key=lambda w: (frequency[w], w),
            )
            if len(rare) >= 2:
                matches.append((sum(1 / frequency[w] for w in rare), other, rare[:5]))
        r["linkedIssues"] = sorted(linked)
        r["otherReferences"] = sorted(refs[n] - by_number.keys())
        r["similar"] = [
            {
                "number": i,
                "title": by_number[i]["title"],
                "state": by_number[i]["state"],
                "terms": words,
            }
            for _, i, words in sorted(matches, key=lambda m: (-m[0], m[1]))[:3]
        ]
        r["emptySections"] = empty_sections(r["body"])
        if number is None:
            del r["body"], r["comments"]
        else:
            r["main"], r["referencingCommits"] = issue_history(n)
            if r["referencingCommits"] is None:
                r["gaps"].append("local main history unavailable")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    commands.add_parser("queue")
    selected = commands.add_parser("pr")
    selected.add_argument("number", type=int)
    selected.add_argument("--discussion", action="store_true")
    triage = commands.add_parser("issues", help="screen open issues or inspect one issue")
    triage.add_argument("number", type=int, nargs="?")
    args = parser.parse_args()
    if args.command == "issues" and args.number is not None and args.number <= 0:
        triage.error("expected a positive issue number")
    try:
        if args.command == "issues":
            result = issues(args.number)
        elif args.command == "queue":
            result = queue()
        else:
            result = pr(args.number, args.discussion)
        print(json.dumps(result))
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
    ) as error:
        sys.exit(
            f"Partial collection ({type(error).__name__}). Check gh auth, rate limits and input, then retry from scratch."
        )


if __name__ == "__main__":
    main()
