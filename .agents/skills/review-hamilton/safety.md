<!-- SPDX-License-Identifier: Apache-2.0 -->

# May the maintainer approve this run?

1. From the trusted root run `python -I dev_tools/skills/collect.py pr NUMBER`.
   Add `--discussion` for full review. Save the snapshot privately. On failure
   retain available evidence, mark gaps and retry with read access. Never
   checkout, install, import, build or test the candidate during inspection.
2. Pin apache/hamilton, PR, target ref, base and head SHAs. Match the actual
   Actions run, event, workflow revision, triggering actor, attempt and tested
   commit (including synthetic merge parents) to that PR. Inspect the PR's
   checks and Actions details directly for **explicit** awaiting-approval
   evidence. The helper filters pull_request runs by head and may miss events
   or include another PR. Check other events and external providers separately.
3. Compare the merge base to the head using pinned Git objects or read-only
   GitHub tree and blob data. Reconcile every old and new path, mode, blob,
   hunk and count with the inventory and inspect the actual merge result.
   Account for renames, deletions, binaries, truncated pages, submodules and
   generated inputs. Resolve every collector gap independently or keep it open.
4. Trace changed inputs through applicable base and proposed workflows,
   reusable actions, build and install scripts, dependencies, hooks, tests,
   fixtures, docs generators and examples. Inspect permission defaults and
   overrides, token and secret exposure, runner persistence, network, caches,
   artifacts and follow-on jobs. Cite concrete effects even outside workflow files.
5. Immediately before each verdict repeat collection and refresh the actual
   run and approval state. Discard stale conclusions on any relevant change
   and restart inspection. If refresh fails, state the last observed revision.

Give the identity, pending state, execution evidence, gaps and next step per run.
**Unsafe** for concrete danger even with gaps. Otherwise **hold** for uncertainty,
including ambiguous identity or pending state. **Safe to approve** only for an
explicitly pending current run with complete inspection and no identified risk.
If confirmed none pending say **no approval pending** separately. That says
nothing about safety. For safety only return now.

## Full review execution boundary

Independently assess the exact local commands and transitive inputs as well.
Run only after a favorable execution risk assessment and only in a disposable
sandbox that enforces no credentials or host sockets, no writes outside scratch,
no uncontrolled network, and limited resources. Use preloaded dependencies.
A worktree alone is insufficient. Without these guarantees, or with unresolved
execution risk, continue statically and identify missing verification. Never
run candidate tools on the host, even to discover tests.
