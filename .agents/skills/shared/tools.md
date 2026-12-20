<!-- SPDX-License-Identifier: Apache-2.0 -->

# Static tracing

Use installed, trusted versions offline on sanitized plain source copies in
scratch. Exclude credentials, configs, symlinks and private inputs. Check CLI
help and record version, exact source revision and files covered.

- Across modules use Graphify. From a fresh source copy run `graphify update . --no-cluster`
  for local AST extraction and `graphify explain SYMBOL --all`. Rebuild a stale
  or unverified graph. Search for string dispatch and registrations even if no
  edge appears.
- For affected Python APIs compare `griffe dump -X -s SOURCE MODULE` on both
  revisions with inspection disabled. Compare parameters, defaults, exports
  and annotations. A stable signature says nothing about stored values.

Confirm each lead in source and behavior. If unsafe, unavailable or incomplete,
record the gap and search definitions, imports, strings, wrappers and consumers
directly. Compare both versions and use focused tests where allowed. Never
install tools into Hamilton or enable remote analysis.
