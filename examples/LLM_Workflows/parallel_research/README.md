<!--
Licensed to the Apache Software Foundation (ASF) under one
or more contributor license agreements.  See the NOTICE file
distributed with this work for additional information
regarding copyright ownership.  The ASF licenses this file
to you under the Apache License, Version 2.0 (the
"License"); you may not use this file except in compliance
with the License.  You may obtain a copy of the License at

  http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing,
software distributed under the License is distributed on an
"AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
KIND, either express or implied.  See the License for the
specific language governing permissions and limitations
under the License.
-->

# Parallel MCP web research

This example uses a small Apache Hamilton DAG to retrieve current web context with
Parallel's MCP server. It does not use an LLM: the DAG searches a topic, selects a
bounded set of result URLs, fetches focused excerpts, and formats them with source
links for a later RAG or research step.

Parallel's `web_search` and `web_fetch` tools work anonymously in fast mode, so no
account or API key is required for this example. Anonymous requests are rate limited.

## Run

From this directory, install the dependencies and pass a topic:

```bash
pip install -r requirements.txt
python parallel_research.py "recent advances in battery recycling"
```

Use `--source-limit` to fetch between one and twenty source pages:

```bash
python parallel_research.py "Apache Hamilton dataflows" --source-limit 3
```

The public MCP endpoint is `https://mcp.parallel.ai/mcp`. The DAG uses a 30-second
timeout for every MCP request. Configure `parallel_mcp_url`,
`request_timeout_seconds`, or `source_limit` in the Hamilton driver when integrating
the modules into another application. Service failures, anonymous rate limits, and
timeouts raise `ParallelMCPError` with the provider response rather than returning
partial or misleading context.

For higher limits, configure an authenticated MCP connection in your application as
described in the [Parallel MCP documentation](https://docs.parallel.ai/integrations/mcp/quickstart).
