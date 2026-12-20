<!-- SPDX-License-Identifier: Apache-2.0 -->

# Re-review a Hamilton PR

Use the fresh `collect.py pr NUMBER --discussion` snapshot from the safety
check. Keep the full review and CI decision tied to the current head.

## Establish what changed

Use the round the maintainer identifies, otherwise the latest substantive
review with a verified commit on this PR. Record its source, reviewer, SHA
and current head. A supplied private report must match the repository and PR.
Keep its contents private. Include outstanding concerns from earlier rounds.

If the reviewed commit is an ancestor of the head, inspect the intervening
changes and distinguish upstream changes from the PR's own diff. On an
unchanged head, check new replies and evidence and reassess the code.
After a rebase, force-push or missing baseline, use the full current PR diff
and report comparison limits. Never infer a fix from a missing commit.
Without prior feedback, report that gap and complete a fresh review.

## Verify each concern

Match each thread's first comment ID to the inline comments and replies.
Include findings in review bodies and top-level comments. Check the original
failure against the current code, affected callers and regression tests.
Verify fixes even when the author reports success or a thread is resolved or outdated.

In the private report, cite the source and current evidence for each concern.
Classify it as fixed, refuted, still open or unverified. State what remains
to be done or checked. Carry open blockers and material uncertainty into the
verdict. Look for regressions introduced by the fixes.

## Draft the follow-up

After the attribution, summarize verified progress, remaining blockers and
new findings. Draft replies in existing threads only when new evidence or
a correction adds value. Keep unchanged concerns in the report without repeating them.
Use fresh inline drafts for new issues. Keep the standard attribution,
suggested changes and details format. Never post or change thread state.
