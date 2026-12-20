---
name: review-hamilton
description: Review or re-review Apache Hamilton PRs and draft feedback, assess CI safety, rank the backlog or learn from resolved feedback. Accepts an optional roadmap.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Review Hamilton contributions

Read the [shared index](../shared/index.md) from a trusted checkout before
collection. Advice only. A public skill cannot grant privileges.

- **Queue or no input** — use the queue collector. Show each open PR once in
  rank order with target, age, review and CI state, risk, related PRs, gaps,
  owner and next action. Investigate CI waits first, then revised responses,
  approved work, remaining review, author waits and drafts. Oldest first within
  a group. Verify possible blocks against check details. Missing checks or a
  pending rollup alone cannot establish an approval wait. Path count estimates
  scope only. Highlight execution, API and persistence risks even for tiny edits.
  Same base and head can share source analysis. Shared paths on the same target
  suggest comparison only. Keep discussions, CI and decisions separate. Check
  totals and duplicates. Flag partial rows first and treat overlap with them as
  unknown. Retry transient failures from scratch. For rejected paths inspect
  escaped tree data by object ID and keep the remaining rows available.
  Report zero explicitly. Stop before individual assessments.
- **CI only** — for `ci-only <PR>` follow [safety](safety.md) and stop.
- **Review** — `review <PR>`, a bare PR number or `#<PR>` requests a full
  review. Strip the leading `#` before validating the number. Follow
  [safety](safety.md) with discussion, then [full review](review.md).
  When prior review feedback exists, include the [re-review](re-review.md) checks.
- **Re-review** — `re-review <PR>` follows the same full review path with
  [re-review](re-review.md) checks even if the head is unchanged or the
  earlier review is only available in a supplied report.
- **Learn** — for `learn <PR>` use [resolved feedback](learn.md) only on request.

For selected routes ask for a positive PR number if missing or invalid.
Handle multiple selections independently, each with fresh evidence.
