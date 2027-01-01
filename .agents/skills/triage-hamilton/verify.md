<!-- SPDX-License-Identifier: Apache-2.0 -->

# Verify an issue

Resolve any reported `gaps` with paginated reads. Missing evidence that could
change a decision means **inconclusive**. State the smallest check that would
resolve it. Age, inactivity and labels alone never establish a resolution.

## Same problem?

Inspect `linkedIssues` (references in either direction) and `otherReferences`
(often PRs) before `similar` (up to three title and inline code matches). Search open
and closed issues by symbol, error and symptom too. A missing match proves little.

Recommend **duplicate** only when the reports share the same underlying failure
or request and the same fix would cover both. Link the canonical thread, explain
the match and preserve unique reproduction details. Different failures in the
same API are related. A recurrence after a fix may be a regression.

## Fixed upstream?

Check `closingPRs`, cross-references and the history of affected symbols on
the current `apache/hamilton` main commit. Verify the full SHA through GitHub.
`referencingCommits` matches issue numbers in local history at that SHA.
Check the actual diffs. A shallow clone may omit older commits and fixes
can land without mentioning the issue.
Check for partial fixes, reverts and later reports. An open fix means **work in
progress**. A closed, unmerged PR supplies no fix.

For **fixed on main**, cite the change reachable from that SHA and evidence
that the original failure is gone. Compare the same inputs, environment and
observable result on the affected revision and main. Use matching regression
test results or an independently written minimal check in isolation. A different
failure, setup error or missing dependency is inconclusive. If verification is
unavailable, report the candidate fix and the missing check. Verify the relevant
package's release separately before suggesting a version to install.

## Enough detail?

Compare the whole thread with the [bug report](../../../.github/ISSUE_TEMPLATE/bug_report.md).
`emptySections` flags empty bodies and template placeholders. Free-form reports and later
comments can already supply the answer. Check actual and expected behavior,
minimal steps or inputs, Hamilton and Python versions, and relevant adapter,
platform or dependency details. For **needs information**, draft only the
questions that block a decision. Avoid asking for secrets or private data.

For a **bug**, identify the violated contract and a focused test. For a
[feature request](../../../.github/ISSUE_TEMPLATE/feature_request.md), identify
the use case and desired change. Questions and documentation reports may need
only a link or correction. Cite the documented contract for **intended behavior**.
Do not require bug reproduction steps for these other cases.
