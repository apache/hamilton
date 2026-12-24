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

"""Print a PPMC/IPMC result or public announcement draft. Never send mail."""

import argparse
import re
import subprocess
from urllib.parse import urlsplit

PACKAGE_DISPLAY_NAMES = {
    "hamilton": "apache-hamilton",
    "sdk": "apache-hamilton-sdk",
    "lsp": "apache-hamilton-lsp",
    "contrib": "apache-hamilton-contrib",
    "ui": "apache-hamilton-ui",
}

PROJECT = "hamilton"

PACKAGE_PATHS = {
    "hamilton": ["hamilton/", "plugin_tests/", "tests/", "pyproject.toml"],
    "sdk": ["ui/sdk/"],
    "lsp": ["dev_tools/language_server/"],
    "contrib": ["contrib/"],
    "ui": ["ui/backend/", "ui/frontend/"],
}


def linkify_prs(text: str) -> str:
    """Replace (#1234) references with full GitHub PR links."""
    return re.sub(
        r"\(#(\d+)\)",
        rf"(https://github.com/apache/{PROJECT}/pull/\1)",
        text,
    )


def get_commit_hash(tag: str) -> str:
    try:
        return (
            subprocess.check_output(["git", "rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}"])
            .decode()
            .strip()
        )
    except subprocess.CalledProcessError:
        return "[INSERT COMMIT HASH]"


def _previous_release(tag: str, package_key: str) -> str | None:
    """Ignore other packages, RCs, the current release and future releases."""
    package = PACKAGE_DISPLAY_NAMES[package_key]
    prefix = f"{package}-v"
    version = tuple(map(int, tag.removeprefix(prefix).split("-")[0].split(".")))
    tags = subprocess.check_output(["git", "tag", "--list", prefix + "*-incubating"], text=True)
    releases = {}
    for candidate in tags.splitlines():
        match = re.fullmatch(re.escape(prefix) + r"(\d+\.\d+\.\d+)-incubating", candidate)
        if match:
            numbers = tuple(map(int, match.group(1).split(".")))
            if numbers < version:
                releases[numbers] = candidate
    return releases[max(releases)] if releases else None


def get_new_contributors(tag: str, package_key: str) -> list[str]:
    """Find authors who contributed to this release but have no commits before the previous tag."""
    try:
        prev_tag = _previous_release(tag, package_key)
        if not prev_tag:
            return []

        paths = PACKAGE_PATHS.get(package_key, [])

        def authors_in_range(rev_range):
            cmd = ["git", "log", "--format=%aN", rev_range, "--"]
            cmd.extend(paths)
            output = subprocess.check_output(cmd).decode().strip()
            return set(output.split("\n")) if output else set()

        current_authors = authors_in_range(f"{prev_tag}..{tag}")
        historical_authors = authors_in_range(prev_tag)
        return sorted(current_authors - historical_authors)
    except subprocess.CalledProcessError:
        return []


def get_changes_since_last_tag(tag: str, package_key: str) -> list[str]:
    """Get notable commits between the previous tag and this one, filtered to package paths."""
    try:
        prev_tag = _previous_release(tag, package_key)
        if not prev_tag:
            return ["[List key changes here]"]

        paths = PACKAGE_PATHS.get(package_key, [])
        cmd = ["git", "log", "--oneline", "--no-merges", f"{prev_tag}..{tag}", "--"]
        cmd.extend(paths)

        lines = subprocess.check_output(cmd).decode().strip().split("\n")
        notable = []
        for line in lines:
            if not line.strip():
                continue
            lower = line.lower()
            if any(skip in lower for skip in ["bump ", "bumps ", "bump-", "dependabot"]):
                continue
            if any(
                skip in lower
                for skip in [
                    "adds missing license",
                    "adds header",
                    "license header",
                    "linting",
                    ".rat-excludes",
                ]
            ):
                continue
            msg = line.split(" ", 1)[1] if " " in line else line
            notable.append(msg)
        return notable[:20] if notable else ["[List key changes here]"]
    except subprocess.CalledProcessError:
        return ["[List key changes here]"]


def generate_vote_result_email(
    package_key: str,
    version: str,
    rc: str,
    *,
    body: str,
    thread: str,
    binding: int,
    against: int,
    nonbinding: int,
    nonbinding_against: int,
    abstentions: int,
) -> str:
    """Report one vote. Both approvals are needed before publication."""
    if min(binding, against, nonbinding, nonbinding_against, abstentions) < 0:
        raise ValueError("Vote counts must be nonnegative.")
    if any(ch.isspace() for ch in thread):
        raise ValueError("Use a single vote thread URL.")
    url = urlsplit(thread)
    if (
        url.scheme != "https"
        or url.netloc != "lists.apache.org"
        or not re.fullmatch(r"/thread/[a-zA-Z0-9_-]+/?", url.path)
    ):
        raise ValueError("Use the https://lists.apache.org/thread/... link for this vote.")
    address, voters = {
        "ppmc": ("dev@hamilton.apache.org", "Hamilton PPMC"),
        "ipmc": ("general@incubator.apache.org", "Incubator PMC"),
    }[body]
    package_name = PACKAGE_DISPLAY_NAMES[package_key]
    passed = binding >= 3 and binding > against
    status = "passed" if passed else "did not pass"
    followup = (
        "We will confirm both approvals before publication."
        if passed
        else "We will address the feedback before proposing another candidate."
    )
    return f"""To: {address}
Subject: [RESULT][VOTE] Release Apache Hamilton {package_name} {version}-incubating (RC{rc})

Hi all,

The {voters} vote on {package_name} {version}-incubating RC{rc} {status}.

{voters} members in favor (+1): {binding}
{voters} members opposed (-1): {against}
Other votes in favor (+1): {nonbinding}
Other votes opposed (-1): {nonbinding_against}
Abstentions (0): {abstentions}

Vote thread: {thread}
{followup}

Thank you to everyone who voted and helped verify this release.

On behalf of the Apache Hamilton PPMC,
[Your Name]
"""


def generate_announce_email(
    package_key: str, version: str, tag: str, changes: list[str], new_contributors: list[str]
) -> str:
    package_name = PACKAGE_DISPLAY_NAMES[package_key]
    pypi_name = PACKAGE_DISPLAY_NAMES[package_key]
    version_incubating = f"{version}-incubating"
    commit_hash = get_commit_hash(tag)

    changes_str = "\n".join(f"  - {linkify_prs(c)}" for c in changes)
    contributors_str = ""
    if new_contributors:
        contributors_str = "\n\nWelcome to our new contributors:\n" + "\n".join(
            f"  - {c}" for c in new_contributors
        )

    return f"""\
Subject: [ANNOUNCE] Apache Hamilton {package_name} {version_incubating} released

Hi everyone,

The Apache Hamilton community is pleased to announce the release of
Apache Hamilton {package_name} {version_incubating}.

Apache Hamilton is a lightweight framework for describing dataflows
in Python. You write regular Python functions, and Hamilton builds a
directed acyclic graph (DAG) that it can execute, validate, and
visualize for you.

Notable changes in this release:
{changes_str}

Install or upgrade via pip:

    pip install {pypi_name}=={version}

The release is available at:
  - PyPI: https://pypi.org/project/{pypi_name}/{version}/
  - Source: https://downloads.apache.org/incubator/{PROJECT}/{package_name}/{version}/
  - Git tag: {tag} ({commit_hash})
  - GitHub: https://github.com/apache/{PROJECT}/releases/tag/{tag}

The KEYS file is available at:
https://downloads.apache.org/incubator/{PROJECT}/KEYS

For documentation and getting started, see:
  - https://hamilton.apache.org/
  - https://github.com/apache/{PROJECT}

Thank you to everyone who contributed to this release!{contributors_str}

On behalf of the Apache Hamilton community,
[Your Name]

---
DISCLAIMER: Apache Hamilton is an effort undergoing incubation at
The Apache Software Foundation (ASF), sponsored by the Apache
Incubator. Incubation is required of all newly accepted projects
until a further review indicates that the infrastructure,
communications, and decision making process have stabilized in a
manner consistent with other successful ASF projects. While
incubation status is not necessarily a reflection of the
completeness or stability of the code, it does indicate that the
project has yet to be fully endorsed by the ASF.
"""


def generate_slack_message(
    package_key: str, version: str, tag: str, changes: list[str], new_contributors: list[str]
) -> str:
    package_name = PACKAGE_DISPLAY_NAMES[package_key]
    pypi_name = PACKAGE_DISPLAY_NAMES[package_key]
    version_incubating = f"{version}-incubating"

    changes_str = "\n".join(f"• {linkify_prs(c)}" for c in changes)

    slack_contributors = ""
    if new_contributors:
        slack_contributors = f"\n:wave: *Welcome new contributors:* {', '.join(new_contributors)}\n"

    return f"""\
:tada: *Apache Hamilton `{package_name}` {version_incubating} released!*

{changes_str}

*Install:* `pip install {pypi_name}=={version}`
*PyPI:* https://pypi.org/project/{pypi_name}/{version}/
*GitHub:* https://github.com/apache/{PROJECT}/releases/tag/{tag}
*Docs:* https://hamilton.apache.org/
{slack_contributors}"""


def main():
    parser = argparse.ArgumentParser(
        description="Generate release announcement emails for Apache Hamilton."
    )
    parser.add_argument(
        "--package",
        required=True,
        choices=list(PACKAGE_DISPLAY_NAMES.keys()),
        help="Which package (hamilton, sdk, lsp, contrib, ui)",
    )
    parser.add_argument("--version", required=True, help="Release version (e.g., 1.90.0)")
    parser.add_argument("--rc", required=True, help="Numeric RC identifier")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--result", choices=["ppmc", "ipmc"], help="Draft one vote result")
    mode.add_argument(
        "--announce", action="store_true", help="Draft public announcements after publication"
    )
    parser.add_argument("--vote-thread")
    for name in (
        "binding-votes",
        "binding-against",
        "nonbinding-votes",
        "nonbinding-against",
        "abstentions",
    ):
        parser.add_argument(f"--{name}", type=int)
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", args.version) or not re.fullmatch(
        r"[0-9]+", args.rc
    ):
        parser.error("Expected a three-part version and numeric RC.")
    counts = (
        args.binding_votes,
        args.binding_against,
        args.nonbinding_votes,
        args.nonbinding_against,
        args.abstentions,
    )
    if args.result:
        if not args.vote_thread or None in counts:
            parser.error("--result requires --vote-thread and all five counts, including zeros.")
        try:
            print(
                generate_vote_result_email(
                    args.package,
                    args.version,
                    args.rc,
                    body=args.result,
                    thread=args.vote_thread,
                    binding=args.binding_votes,
                    against=args.binding_against,
                    nonbinding=args.nonbinding_votes,
                    nonbinding_against=args.nonbinding_against,
                    abstentions=args.abstentions,
                )
            )
        except ValueError as error:
            parser.error(str(error))
        return
    if args.vote_thread or any(count is not None for count in counts):
        parser.error("Use --result for vote tallies.")
    final_tag = f"{PACKAGE_DISPLAY_NAMES[args.package]}-v{args.version}-incubating"
    rc_tag = f"{final_tag}-RC{args.rc}"
    for tag in (rc_tag, final_tag):
        if get_commit_hash(tag) == "[INSERT COMMIT HASH]":
            parser.error(f"Missing release tag: {tag}")
    changes = get_changes_since_last_tag(rc_tag, args.package)
    contributors = get_new_contributors(rc_tag, args.package)
    print(generate_announce_email(args.package, args.version, final_tag, changes, contributors))
    print("\nSlack draft\n")
    print(generate_slack_message(args.package, args.version, final_tag, changes, contributors))


if __name__ == "__main__":
    main()
