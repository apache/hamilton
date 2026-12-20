<!-- SPDX-License-Identifier: Apache-2.0 -->

# What can an existing user observe?

For each changed contract record caller, base result, proposed result and
source or test that distinguishes them. Separate intended corrections from
breaks. Ask for a migration, a maintainer decision or a deprecation schedule
using `warn_starting` and `fail_starting` in `hamilton/dev_utils/deprecation.py`.
Check warning category, timing and errors as well as successful output.

- For documentation check the promise against the implementation, public
  docstrings, examples and links. Follow code routes only for affected behavior.
- For Python APIs and cross-module changes use [static tracing](tools.md).
  Compare omission with explicit values including `False`, `None` and empty
  values. Check that passing a retired option still triggers the expected
  warning or error even when its value is falsy. Exercise old and new callers.
- For graph, validation or execution changes follow [runtime paths](runtime.md).
- For stored data, IO or plugins trace a round trip through old readers and new
  writers, including recovery from partial writes. Check key names, identity,
  types and privacy. ADR 2609-02 keeps legacy SQL query/table_name filing even
  when operation differs. Follow metadata through wrappers to consumers such
  as MLflow's log_artifact. A truthy placeholder can become a filesystem path.
  Confirm discussion leads such as #1822 against the target sources.

For maintenance, compare placement in core, plugin, contrib or example with
nearby implementations. Prefer an existing extension point over parallel logic.
Keep vendors optional and check core imports without extras. Assess naming,
typing and style against neighbors, setup and cleanup costs, complexity,
duplication, concise happy and failure tests, integration coverage, docs and
examples. For each requested change give a concrete consequence and smallest
remedy. Distinguish polish from blockers.
