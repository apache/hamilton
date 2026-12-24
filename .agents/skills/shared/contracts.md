<!-- SPDX-License-Identifier: Apache-2.0 -->

# What changes for existing users?

For each affected caller, compare the base and proposed behavior. Cite a test
or source location that distinguishes them. Check the target branch's
[design decisions](../../../writeups/adr/README.md) and follow superseding
records. Distinguish intended fixes from breaks that need migration, a
maintainer decision or a deprecation schedule (`warn_starting` and
`fail_starting` in [deprecation.py](../../../hamilton/dev_utils/deprecation.py)).

## Follow the affected paths

- **Python APIs.** [Trace callers](tools.md) across modules. Compare omitted
  arguments with explicit `False`, `None` and empty values. For example, a
  truthiness check can silently suppress the warning for a retired option
  passed as `False`. Check warning category, timing, errors and results.
- **Graphs and execution.** Follow the [runtime checks](runtime.md) for graph
  construction, validation, hooks and execution.
- **Storage, I/O and plugins.** Try old readers with new output and the reverse.
  Check keys, types, identity, privacy and recovery after partial writes.
  Trace metadata through wrappers to consumers. Can a placeholder become a
  file path? Can a new operation label move data out of a legacy field?
- **Documentation.** Compare promises, public docstrings and examples with the
  implementation. Check links. Trace only the behavior the text describes.

## What will maintainers have to support?

Compare the change with nearby code and existing extension points. Does it
belong in core, a plugin, contrib or an example? Check core imports without
vendor extras, naming, typing, duplication, setup and cleanup. Look for focused
tests covering success, failures and integration boundaries. Flag redundant
mocks or assertions when they obscure the behavior.
