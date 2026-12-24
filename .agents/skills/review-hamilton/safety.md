<!-- SPDX-License-Identifier: Apache-2.0 -->

# May the maintainer approve this run?

## Inspect without executing

1. Run `python -I dev_tools/skills/collect.py pr NUMBER` from the trusted root
   or use the [read-only fallback](../shared/index.md). Include `--discussion`
   for a full review. Save the snapshot privately. Never check out, install,
   import, build or test the candidate during this assessment.
2. Match the apache/hamilton PR, target branch, base and head commits to the
   actual run, event, workflow revision, actor, attempt and tested commit.
   Verify synthetic merge parents. Inspect checks and run details for explicit
   approval waits. The collector filters pull_request runs by head, which can
   include another PR or miss other events and external providers.
3. Compare merge base to head using pinned Git objects or read-only trees and
   blobs. Reconcile old and new paths, modes, blobs, hunks and counts. Inspect
   the actual merge result. Account for renames, deletions, binaries, truncated
   pages, submodules and generated inputs. Resolve gaps or keep them visible.
4. Trace changed inputs through base and proposed workflows, reusable actions,
   builds, dependencies, hooks, fixtures, tests, docs generators and examples.
   Check permissions, tokens, secrets, runner persistence, network, caches,
   artifacts and downstream jobs. Explain what could execute and with what access.

## Decide for each run

Immediately before reporting, refresh the snapshot, run and approval state.
Restart on relevant changes. On refresh failure give the last observed revision.
Report the run identity, pending state, evidence, gaps and next action.

| Evidence | Advice |
| --- | --- |
| Concrete danger, even with other gaps | **Unsafe** |
| Uncertain identity, approval state or execution risk, or incomplete inspection | **Hold** |
| Explicitly pending, current, fully inspected and no identified risk | **Safe to approve** |

If confirmed, report **no approval pending** separately. It says nothing about
safety. Stop here for `ci-only`.

## Running tests during a full review

Independently assess the local commands and everything they load. Look for an
available disposable environment with preloaded dependencies, no credentials
or host sockets, scratch-only writes, controlled network and resource limits.
A worktree or virtual environment alone cannot enforce these limits.

When the commands are safe and isolation is verified, run the
[focused checks](../shared/verify.md). Otherwise, keep candidate code off the
host, including test discovery. Inspect existing CI job logs for the exact
revision and relevant tests. Report what CI covered, why local checks could
not run and the exact commands still needed. A green rollup alone is insufficient.
