---
name: author-hamilton
description: Plan, implement or self-review a contribution to apache/hamilton itself. Accepts an optional roadmap. For building user DAGs use hamilton-dev-workflow.
argument-hint: '[plan|implement|self-review] <change or diff> [roadmap]'
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Prepare a Hamilton change

Read the [shared ground rules](../shared/index.md). Use the requested target
or the change's existing base, defaulting to upstream main. Record the base
commit. For a standalone self-review, go directly to **Self-review**.

## Plan by default

Identify the caller, current behavior and desired result. Ask if the problem
is unclear. Search history by caller and symptom. Compare competing fixes
using `python -I dev_tools/skills/collect.py queue` or read-only PR search.
If offline, name the gap and how to retry.

Use the [compatibility checks](../shared/contracts.md) to explain the smallest
change, what it preserves and its maintenance cost.
Keep unrelated requests separate. Stop here for a plan.

## Implement the plan on request

For behavior changes, reproduce the failure on the base, make the agreed
fix and [run the same checks](../shared/verify.md) again.
For prose, check meaning, examples, links and applicable hooks.

Review the complete diff as below. Draft the PR using the
[project template](../../../.github/PULL_REQUEST_TEMPLATE.md) or its linked
contrib template. Keep its sections and mark only verified items. Include
user impact, alternatives, checks, gaps and any documentation or migration needs.

## Self-review

Compare the existing diff with its target using the [compatibility checks](../shared/contracts.md).
Report findings, evidence and gaps without editing the diff.
For untrusted patches follow the [PR execution rules](../review-hamilton/safety.md)
before running anything.
