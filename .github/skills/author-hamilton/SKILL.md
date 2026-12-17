---
name: author-hamilton
description: Plan, implement or self-review a contribution to apache/hamilton itself. Accepts an optional roadmap. For building user DAGs use hamilton-dev-workflow.
argument-hint: '[plan|implement|self-review] <change or diff> [roadmap]'
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Prepare a Hamilton change

Start with the [shared index](../shared/index.md). Ask for the problem if missing.
Separate unrelated requests. For an unspecified action, plan against upstream main unless the
request or existing work identifies another target. Record the actual base SHA,
user-visible failure and desired result. Check open work with the queue collector
and search history by caller and symptom. Compare overlapping fixes before
proposing edits. If offline, name the unchecked overlap and how to retry.

Apply the shared contract checks to the proposed change. Explain the smallest
fix, what it preserves and what it costs. Stop here for planning requests.

For a standalone self-review inspect the existing diff against the target
without editing it. Report findings, evidence and gaps. Treat untrusted patches
as PRs under the [execution boundary](../review-hamilton/safety.md).

When implementation is authorized, protect local edits and work only on the
agreed change. For behavior changes demonstrate a failing regression on the
base, implement the fix, then run the same checks on the result. Follow the [verification guide](../shared/verify.md).
Self-review the complete diff against the same contracts. For prose alone check
the rendered meaning, links and examples and run applicable hooks.

Draft a PR using [.github/PULL_REQUEST_TEMPLATE.md](../../../.github/PULL_REQUEST_TEMPLATE.md)
or its linked contrib template. Keep the sections and mark only proven items.
Include user impact, alternatives, actual checks, gaps and documentation or
migration needs. Keep private context separate.
