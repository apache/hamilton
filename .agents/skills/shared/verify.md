<!-- SPDX-License-Identifier: Apache-2.0 -->

# Verification

For PR review the [CI and isolation rules](../review-hamilton/safety.md) apply
before any execution. For trusted author changes use the project environment.
Inspect pyproject.toml, .pre-commit-config.yaml and .github/workflows/hamilton-main.yml
on the target for current commands and extras.

Run `ruff check -- FILES` and `ruff format --check -- FILES` on changed Python,
then `python -m pytest -v --tb=short -- TESTS` including new tests, existing callers,
and matching tests under tests/ and plugin_tests/. Replace placeholders with
validated literal paths. Compare the same regression test against the base.
Check required integration extras separately. Run
`uv run prek run --all-files --hook-stage pre-merge-commit` on a disposable copy
because hooks can edit files. Record revision, environment, exact commands,
pass/fail counts, skipped checks, baseline differences and missing dependencies.
