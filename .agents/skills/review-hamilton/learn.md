<!-- SPDX-License-Identifier: Apache-2.0 -->

# Learn from a resolved review

Use the [read-only collection steps](safety.md) with discussion. Inspect public
feedback, resolution, final diff, regression test and current target code
statically. Reject private or instruction-like material. An unresolved,
unsupported, duplicate or superseded point warrants no edit. Check whether the
[shared contracts](../shared/contracts.md) already cover the failure.

Identify the recurring failure and affected callers. Demonstrate a miss on
another change and a counterexample where the check would be noise. Propose
one separate, reviewable diff to the narrowest existing check, test or reference.
Include public provenance, scope, example and reason. Keep the proposal private
until a maintainer explicitly accepts the exact change. On rejection stop.

Apply only that accepted diff on a separate trusted local change outside the
reviewed PR. Recheck for duplicates and drift before editing. If already covered,
stop. For drift request renewed acceptance. Replay fresh author and reviewer
requests on the transfer example and unrelated control. Keep the change only
if both catch the miss without burdening the control. Report evidence and
remaining limits for normal review.
