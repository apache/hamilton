<!-- SPDX-License-Identifier: Apache-2.0 -->

# Verify the change

Use the project environment for trusted author changes. For a PR, follow the
[execution rules](../review-hamilton/safety.md) first. Identify the relevant
tests even when local execution is unavailable.

1. Check the target's `pyproject.toml` and CI workflows for dependencies and
   commands. Include new tests, affected callers and matching cases under
   `tests/` and `plugin_tests/`. Check plugin extras separately.
2. Run `python -m pytest -v --tb=short -- TESTS` on the reviewed revision and
   compare the same regression on the base. Run `ruff check -- FILES` and
   `ruff format --check -- FILES` on changed Python. Use validated literal paths.
3. When the project's hooks are available, follow its CI command for `prek`
   on a disposable copy because hooks can edit files. Missing hooks don't
   prevent focused tests. Report any required CI checks left outstanding.

Record revision, environment, commands, pass/fail counts, skips, baseline
differences and missing dependencies. Keep local results separate from CI
and author reports.
