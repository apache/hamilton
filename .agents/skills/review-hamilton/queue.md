<!-- SPDX-License-Identifier: Apache-2.0 -->

# Which PR needs attention next?

Use `python -I dev_tools/skills/collect.py queue` or the
[read-only fallback](../shared/index.md) to list all open PRs, including drafts.
Check the total and duplicates. Retry transient failures from scratch.
Show incomplete rows first and mark their overlap unknown. For rejected paths,
inspect escaped tree entries by object ID. Keep the other rows available.

Group by next action, oldest first within each group. Investigate possible CI
waits first, then revised responses, approved work, remaining reviews, author
waits and drafts. Verify actual approval waits in the run details. Missing
checks or a pending status alone are inconclusive.

Show each PR once with target, age, review and CI state, risk, related PRs,
gaps, owner and next action. Even a one-line change can affect execution,
an API or stored data. Compare old and new paths on the same target for
overlap. Reuse source analysis only for identical base and head commits.
Keep discussion and CI separate for each PR. Report an empty queue explicitly.
Stop before individual reviews or approval decisions.
