<!-- SPDX-License-Identifier: Apache-2.0 -->

# Follow execution

Compare node names, dependencies, tags and types at construction, then results,
overrides, cache behavior, failures and resource cleanup during execution.
Keep graph definition independent of executor choice.

For type checks compare input validation with lifecycle input and return
checking in `hamilton/lifecycle/default.py`. For tuples exercise mixed positions,
wrong lengths and types, empty, bare and variadic forms including three values.

Search for hook names as strings in sync and async paths. AsyncDriver checks
and dispatches "post_graph_execute" dynamically. Check callback arguments,
ordering, exceptions and cancellation. Consult `docs/reference/lifecycle-hooks/index.rst`
for supported plugin compatibility and experimental boundaries.
