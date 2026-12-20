<!-- SPDX-License-Identifier: Apache-2.0 -->

# Full review

Read each changed text file in full at the pinned head (base for deletions).
Check callers, tests and relevant ADRs. Report any gaps in file coverage.
Apply [contracts](../shared/contracts.md) and, within the execution boundary,
[verification](../shared/verify.md).

Match reviews, issue comments, inline replies and thread resolutions by ID
and revision. Automatically include the [re-review checks](re-review.md) if
any contain substantive review feedback or a supplied prior review matches
this repository and PR. Include resolved threads and unchanged heads. Ignore
routine status notices. If discussion is incomplete, report the gap and
continue with the available evidence. Never ask the user to select a mode.

Save a private Markdown report named pr-NUMBER.md in the attempt directory.

- Include title, author, canonical URL, revisions, refreshed CI assessment and
  discussion status. Record contract changes and roadmap impact. Report findings
  or gaps for vendor neutrality, style, architecture and placement, test coverage,
  test conciseness, and documentation and examples. Check for vendor lock-in,
  redundant mocks and assertions, and inaccurate public docstrings.
- List tests and outcomes, Ruff lint and formatting results, import or dependency
  issues, skipped checks and next steps.
- **Ready to merge** requires sufficient evidence and no blockers. **Needs a few
  items** covers localized corrections. **Needs significant work** covers
  fundamental design, correctness or coverage problems. Withhold readiness
  when evidence is insufficient and say what would resolve it.
- Include a copyable summary and separate inline drafts as described below.

Return the verdict, separate CI decision, up to three most consequential
findings and a link to the saved report. Flag any failure to save.

When actionable feedback suggests a reusable check missing from the skills,
end the private summary with one sentence naming the candidate lesson and
asking whether to run `learn <PR>` for this PR. If the feedback is still open,
offer to evaluate it once resolved. Skip one-off or already covered points.
Keep the offer out of GitHub drafts. Run [Learn](learn.md) only on request.
Accepting the offer authorizes evaluation only. Any edit still requires
maintainer approval of the exact diff.

## GitHub review drafts

Keep drafts in the private report. Begin the summary with these lines.

```markdown
<LLM model + exact versions> was used in reviewing the PR and drafting this response, reviewed by <handle> before posting.

---
```

Use verified model names and exact versions for review and drafting, and the
human reviewer's GitHub @handle. Leave unknown fields as visible placeholders
and flag them outside the draft. The reviewer must read the draft and confirm
the attribution before posting.

Thank the contributor for opening the PR and name what it improves. On a
re-review, acknowledge fixes verified since the last round. State what must
change before merging and why, including regressions or unsafe breaking changes.
Keep blockers visible above the fold. If none remain, say so and flag any
verification gaps. Mark nits, style requests and suggestions as optional.
Ask politely or propose a follow-up PR.

Put supporting detail, when present, in a single collapsible block.

```markdown
<details>
<summary><h3>Detailed Review</h3></summary>

[Evidence, reproductions, test results and limits]

</details>
```

For each requested change, draft an inline comment on the current file and
diff line or range. Label it blocking, suggestion or nit. Explain the effect
and always suggest a concrete edit. Use a GitHub `suggestion` block for a
safe, exact replacement. For broader fixes, describe the edit and how to
verify it. If no valid anchor exists, flag the gap and draft a file comment.
