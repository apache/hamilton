<!-- SPDX-License-Identifier: Apache-2.0 -->

# Trace a Python change

On both revisions follow definitions, exports, imports, wrappers and consumers.
Search for string dispatch and registrations that a call graph can miss.
Compare signatures, defaults, annotations and behavior.

## Optional cross-checks

Use these tools when already available and safe. Run trusted versions offline
on fresh, sanitized plain source copies without configs, symlinks, credentials
or private inputs. Check CLI help and record version, revision and coverage.

- For cross-module calls, use Graphify's local AST extraction with
  `graphify update . --no-cluster` and `graphify explain SYMBOL --all`.
- For API changes, compare `griffe dump -X -s SOURCE MODULE` on both revisions
  with runtime inspection disabled.

Verify leads in source and focused tests where allowed. If a tool is missing,
unsafe or incomplete, continue manually and report any gaps. Never install
tools into Hamilton or enable remote analysis.
