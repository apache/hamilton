---
name: hamilton-pr-review
description: Review an Apache Hamilton pull request end-to-end - fetch the PR, check it out locally, run lint and tests, evaluate vendor neutrality, code style, placement, test coverage, and documentation, then produce a mergeability verdict with ready-to-post GitHub review comments. Use when asked to review a Hamilton PR.
argument-hint: '<PR number>'
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

Read and follow the [Hamilton skill](../../../.agents/skills/hamilton-pr-review/SKILL.md)
from this trusted checkout. Resolve its links relative to that file.

Request: $ARGUMENTS
