---
name: review-hamilton
description: Review Apache Hamilton PRs and prior feedback, draft pending reviews, assess CI safety, rank the backlog or learn from resolved feedback. Accepts an optional roadmap.
argument-hint: '[<PR>|queue|ci-only <PR>|learn <PR>] [roadmap]'
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Review Hamilton contributions

Start with the [shared ground rules](../shared/index.md) in a trusted checkout.
For multiple PRs, gather fresh evidence for each.

| Request | Result |
| --- | --- |
| A PR number | [Check CI safety](safety.md), then [review the change](review.md) and prior feedback. Give separate CI and merge decisions plus a local draft. |
| `ci-only <PR>` | [Assess the pending run](safety.md) without executing the PR. Stop there. |
| `queue` or no input | [Rank open PRs](queue.md) and identify who can move each one forward. |
| `learn <PR>` | [Propose a reusable check](learn.md) from resolved feedback. |

Accept `review <PR>` and `re-review <PR>` as aliases for a full review.
Strip one optional leading `#`. Ask for a positive decimal number if a
selected task lacks a valid PR. Never submit a review or approve CI.
