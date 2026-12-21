# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.

import importlib
import sys
from pathlib import Path

import pytest

from hamilton import base, driver

EXAMPLE_DIRECTORY = Path(__file__).parents[2] / "examples/LLM_Workflows/parallel_research"
sys.path.insert(0, str(EXAMPLE_DIRECTORY))
parallel_research = importlib.import_module("parallel_research")


def test_hamilton_execution_searches_fetches_and_formats_context(monkeypatch):
    calls = []

    def call_tool(tool_name, arguments, mcp_url, timeout_seconds):
        calls.append((tool_name, arguments, mcp_url, timeout_seconds))
        if tool_name == "web_search":
            return {
                "results": [
                    {"url": "https://example.com/one"},
                    {"url": "https://example.com/two"},
                    {"url": "https://example.com/one"},
                ]
            }
        return {
            "results": [
                {
                    "title": "Example source",
                    "url": "https://example.com/one",
                    "excerpts": ["A useful excerpt."],
                }
            ]
        }

    monkeypatch.setattr(parallel_research.parallel_mcp, "call_tool", call_tool)
    workflow = driver.Driver({"source_limit": 2}, parallel_research, adapter=base.DefaultAdapter())

    result = workflow.execute(["research_context"], inputs={"topic": "Hamilton dataflows"})

    assert result["research_context"] == (
        "## Example source\nSource: https://example.com/one\n\nA useful excerpt."
    )
    assert [call[0] for call in calls] == ["web_search", "web_fetch"]
    assert calls[1][1]["urls"] == ["https://example.com/one", "https://example.com/two"]
    assert calls[0][1]["session_id"] == calls[1][1]["session_id"]


def test_selected_urls_is_bounded_and_rejects_invalid_limits():
    results = [{"url": "https://example.com/a"}, {"url": "https://example.com/b"}]

    assert parallel_research.selected_urls(results, source_limit=1) == ["https://example.com/a"]
    with pytest.raises(ValueError, match="between 1 and 20"):
        parallel_research.selected_urls(results, source_limit=21)


def test_service_errors_are_clear_and_do_not_return_context(monkeypatch):
    def fail(*args, **kwargs):
        raise parallel_research.parallel_mcp.ParallelMCPError("anonymous rate limit reached")

    monkeypatch.setattr(parallel_research.parallel_mcp, "call_tool", fail)
    workflow = driver.Driver({}, parallel_research, adapter=base.DefaultAdapter())

    with pytest.raises(parallel_research.parallel_mcp.ParallelMCPError, match="rate limit"):
        workflow.execute(["research_context"], inputs={"topic": "Hamilton dataflows"})
