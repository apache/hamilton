---
name: hamilton-pr-review
description: Review an Apache Hamilton pull request end-to-end - fetch the PR, check it out locally, run lint and tests, evaluate vendor neutrality, code style, placement, test coverage, and documentation, then produce a mergeability verdict with ready-to-post GitHub review comments. Use when asked to review a Hamilton PR.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Hamilton PR Review

Review a Hamilton PR from the apache/hamilton repository.

The PR number is provided in the request. Ask for a positive PR number if
missing or invalid.

## Instructions

1. **Fetch the PR details** using `gh pr view <PR> --repo apache/hamilton --json title,body,author,files,additions,deletions,baseRefName,headRefName` and `gh pr diff <PR> --repo apache/hamilton` to get the full diff. Also fetch PR comments with `gh api repos/apache/hamilton/pulls/<PR>/comments` and review comments with `gh api repos/apache/hamilton/pulls/<PR>/reviews`.

2. **Fetch and test the PR locally.**
   - Record the current branch so you can return to it later.
   - Fetch the PR branch: `gh pr checkout <PR> --repo apache/hamilton`
   - Install the project in dev mode if not already: `pip install -e ".[dev]"` (or use the existing venv)
   - Run ruff to check linting/formatting on changed files: `ruff check <changed_files>` and `ruff format --check <changed_files>`
   - Identify and run the relevant tests:
     - If the PR modifies files in `hamilton/`, find corresponding tests in `tests/` (e.g., `hamilton/foo.py` -> `tests/test_foo.py`)
     - If the PR adds new test files, run those directly
     - Run with: `pytest <test_files> -v --tb=short`
   - If tests fail, note the failures in the review. If tests pass, confirm that.
   - If the PR touches integration-specific code (plugins, contrib), check if extra dependencies are needed and note that.

3. **Understand the change context.** For each file changed, read the full current file in the repo to understand the surrounding code style, patterns, and conventions. Do not review the diff in isolation — understand where it lives.

4. **Perform the review across these dimensions:**

### (1) Vendor Neutrality
- Hamilton is an Apache project. Check that the PR does not introduce vendor-specific lock-in, branding, or dependencies that favor one company/cloud/tool over others.
- Flag any references to specific commercial products that should be abstracted or made pluggable.
- Check imports and dependencies for vendor-specific packages that could be made optional.

### (2) Code Style Consistency
- Compare the PR's code style against the existing codebase: naming conventions, docstring style, type annotations, import ordering, module organization.
- Check for consistency with Hamilton's patterns (e.g., decorator usage, node/function patterns, how modules are structured).
- Flag deviations from the established style in the files being modified.

### (3) Right Place for the Change
- Is this change in the correct module/package? Does it belong in core, plugins, contrib, or examples?
- Does it duplicate functionality that already exists elsewhere?
- Does it follow Hamilton's architecture (e.g., separation of graph definition from execution)?

### (4) Test Coverage
- Are there tests for the new/changed functionality?
- Do the tests cover edge cases, error paths, and the happy path?
- Are integration points tested?
- Flag any untested code paths.

### (5) Test Conciseness
- Are the tests focused and minimal? No unnecessary setup, no over-mocking, no redundant assertions?
- Do test names clearly describe what they test?
- Could any tests be simplified or combined without losing coverage?

### (6) Documentation & Examples
- If the PR adds new functionality, is there corresponding documentation?
- Should any existing docs be updated to reflect this change?
- Are there examples that should be added or updated?
- Check if docstrings are present and accurate for public APIs.

5. **Produce the final assessment:**

### (7) Mergeability Verdict
Classify the PR into one of three categories:
- **Ready to merge**: No blocking issues, at most minor nits.
- **Needs a few items**: Small number of concrete, actionable items before merge.
- **Needs significant work**: Fundamental issues with approach, coverage, or design.

Explain the reasoning clearly.

### (8) Draft Review Responses
Draft GitHub review comments I can post. Format them as:

**Overall Review Comment:**
> [A summary comment for the PR review]

**Inline Comments** (if applicable):
For each specific issue, provide:
- File and line reference
- The comment text
- Whether it's a blocking issue, suggestion, or nit

Keep the tone constructive, respectful, and specific. Provide concrete suggestions for fixes rather than vague criticism. Acknowledge what the PR does well.

### (9) Local Test Results
Include a summary of:
- Which tests were run and their pass/fail status
- Any ruff linting or formatting issues found
- Any import or dependency issues encountered

6. **Write the review to a file.** Save the complete review to `/tmp/hamilton-pr-reviews/pr-<PR>.md`. The file should contain:
   - PR title, author, and link
   - Each review dimension with findings
   - The mergeability verdict
   - Local test results summary
   - The draft review comments (overall + inline), clearly formatted so they can be copy/pasted directly into GitHub

   Tell the user the file path so they can open and review it. Also print a brief summary to the conversation (verdict + top 3 issues), but keep the detailed review in the file.

7. **Clean up.** After the review is complete, switch back to the branch recorded in step 2 (e.g., `git checkout main`). Do NOT leave the repo on the PR branch.
