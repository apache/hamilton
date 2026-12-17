<!-- SPDX-License-Identifier: Apache-2.0 -->

# Full review

Read the pinned changes in surrounding files, callers, tests and relevant ADRs.
Match reviews, issue comments, inline replies and thread resolutions by ID
and revision. Verify outstanding claims against current code. Avoid repeating
resolved feedback. Apply [contracts](../shared/contracts.md) and, within the
execution boundary, [verification](../shared/verify.md).

Save a private Markdown report named pr-NUMBER.md in the attempt directory.

- Include title, author, canonical URL, revisions, refreshed CI assessment and
  discussion status. Record evidence by contract and maintenance dimension,
  roadmap effect, exact verification results, gaps and next steps.
- **Ready to merge** requires sufficient evidence and no blockers. **Needs a few
  items** covers localized corrections. **Needs significant work** covers
  fundamental design, correctness or coverage problems. Withhold readiness
  when evidence is insufficient and say what would resolve it.
- Draft a constructive overall comment noting what works. For each issue give
  a pasteable draft with current file and line, blocking/suggestion/nit,
  user consequence and concrete remedy. Keep unsupported claims out.

Return the verdict, separate CI decision, up to three most consequential
findings and a link to the saved report. Flag any failure to save.
