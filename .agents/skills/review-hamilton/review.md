<!-- SPDX-License-Identifier: Apache-2.0 -->

# Review a Hamilton PR

## What changed for users?

Read each changed text file at the pinned head in full (base for deletions).
Trace callers with the [compatibility checks](../shared/contracts.md).
For a bug fix, look for other paths to the same failure. Follow the
[execution rules](safety.md) for focused tests or CI evidence.

Match reviews, issue comments, inline replies and thread resolutions by ID
and revision. If any contain substantive feedback or a supplied report matches
this PR, [verify prior concerns](re-review.md) automatically, even on an
unchanged head. Ignore routine notices. Flag incomplete discussion or files.

## Which findings belong in the review?

Group findings by cause. Check each against the PR description, commits,
linked changes and discussion. Drop disproven claims and avoid repeating
existing comments. Keep unresolved blockers in the verdict. Focus new
comments on problems the PR introduces or exposes.

Ask a nonblocking question if concrete evidence suggests a simpler way to
meet the need. For example, if a new core option duplicates a plugin hook,
point to the hook and ask which caller it cannot serve. Skip questions
already answered. Keep independent defects visible.

## What should the maintainer decide?

Save `pr-NUMBER.md` privately with title, author, URL, revisions, refreshed
CI advice, discussion status, roadmap impact and a separate merge verdict.
Refresh the [CI assessment](safety.md) just before reporting.

| Verdict | When to use it |
| --- | --- |
| **Ready to merge** | Adequate evidence and no blockers |
| **Needs a few items** | Localized fixes |
| **Needs significant work** | Fundamental design, correctness or coverage issues |

Withhold readiness when evidence is missing. Say what would settle it.

## Draft one copyable review in the report

Keep private inputs, local paths, CI approval advice and inline drafts outside
the body. Start with the following attribution.

```markdown
<LLM model + exact versions> was used in reviewing the PR and drafting this response, reviewed by <handle> before posting.

---
```

Use verified model versions and the human reviewer's GitHub @handle. Leave
unknowns visible in pending drafts and flag them privately. Human review
and confirmation of attribution are required before public submission.

Thank the contributor and name the improvement or verified fixes. Explain
remaining blockers and why they matter, or say none remain. Call out gaps.
Mark suggestions and nits optional.

Include one expandable block even for clean reviews and follow-ups. Provide
enough public evidence to reproduce every finding, including inline ones.
Adapt headings and omit empty sections.

```markdown
<details>
<summary><h3>Detailed Review</h3></summary>

### Findings and evidence

[Affected caller, source links, reproduction, base versus head, consequence,
fix and regression test. Include useful examples or comparison tables.]

### Scope and compatibility

[Prior concerns and current evidence. Findings or gaps for compatibility,
vendor neutrality, placement, style, test coverage and conciseness, docs
and examples.]

### Verification and limits

[Revision, environment, commands, test counts, Ruff lint and formatting,
imports, missing dependencies, baseline differences, CI coverage and skips.]

</details>
```

Draft one comment per requested change on the current diff line or range.
Label it blocking, suggestion or nit. Explain the consequence and smallest fix.
Use a GitHub `suggestion` block for a safe exact edit. Otherwise describe
the change and how to verify it. Flag missing anchors and draft a file comment.

## Handoff

Return the verdict, separate CI decision, up to three most consequential
findings and a link to the saved report. Flag any failure to save.

For every review, including clean reviews and follow-ups, honor the user's
posting preference for that PR.

- Explicit request or acceptance of the offer below — [create the pending
  review](pending.md) without asking again. Report the result in the reply.
- Explicit local-only request — keep the draft local.
- Otherwise always ask “Would you like me to create a pending GitHub review
  for #NUMBER with this body and any inline comments?”

Separately, when actionable feedback suggests a reusable check missing from
the skills, name the candidate lesson privately and offer `learn <PR>` once
resolved. Skip one-off or already covered points. Keep the offers independent.
Run [Learn](learn.md) only on request. Any edit requires maintainer approval
of the exact diff.
