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

"""A Hamilton DAG that gathers current web context through Parallel's MCP server."""

from __future__ import annotations

import argparse
import re
import uuid
from typing import Any

import parallel_mcp

from hamilton import base, driver


def parallel_mcp_url() -> str:
    """Return Parallel's keyless MCP endpoint."""
    return "https://mcp.parallel.ai/mcp"


def request_timeout_seconds() -> float:
    """Return the maximum time to wait for each MCP tool call."""
    return 30.0


def search_limit() -> int:
    """Return the number of candidates requested from search before filtering."""
    return 10


def source_limit() -> int:
    """Return the maximum number of pages to fetch for the research context."""
    return 5


def search_objective(topic: str) -> str:
    """Describe the research goal given to Parallel Search."""
    return f"Find reliable, current web sources that explain {topic}."


def search_queries(topic: str) -> list[str]:
    """Create a concise keyword query from the supplied topic."""
    keywords = re.findall(r"[A-Za-z0-9][A-Za-z0-9_-]*", topic)[:6]
    if not keywords:
        raise ValueError("topic must contain at least one word.")
    return [" ".join(keywords)]


def session_id() -> str:
    """Create an identifier shared by the related search and fetch calls."""
    return str(uuid.uuid4())


def search_response(
    search_objective: str,
    search_queries: list[str],
    session_id: str,
    parallel_mcp_url: str,
    request_timeout_seconds: float,
) -> dict[str, Any]:
    """Search the web using Parallel's free, anonymous MCP tier."""
    return parallel_mcp.call_tool(
        "web_search",
        {
            "objective": search_objective,
            "search_queries": search_queries,
            "session_id": session_id,
        },
        parallel_mcp_url,
        request_timeout_seconds,
    )


def search_results(search_response: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract search results while tolerating an empty response."""
    results = search_response.get("results", [])
    if not isinstance(results, list):
        raise parallel_mcp.ParallelMCPError("Parallel MCP search returned invalid results.")
    return results


def selected_urls(search_results: list[dict[str, Any]], source_limit: int) -> list[str]:
    """Choose unique HTTP(S) URLs, bounded by the requested source count."""
    if not 1 <= source_limit <= 20:
        raise ValueError("source_limit must be between 1 and 20.")
    urls: list[str] = []
    for result in search_results:
        url = result.get("url")
        if isinstance(url, str) and url.startswith(("https://", "http://")) and url not in urls:
            urls.append(url)
        if len(urls) == source_limit:
            break
    return urls


def fetch_response(
    selected_urls: list[str],
    search_objective: str,
    search_queries: list[str],
    session_id: str,
    parallel_mcp_url: str,
    request_timeout_seconds: float,
) -> dict[str, Any]:
    """Fetch focused excerpts for the selected source URLs."""
    if not selected_urls:
        return {"results": []}
    return parallel_mcp.call_tool(
        "web_fetch",
        {
            "urls": selected_urls,
            "objective": search_objective,
            "search_queries": search_queries,
            "session_id": session_id,
        },
        parallel_mcp_url,
        request_timeout_seconds,
    )


def page_sources(fetch_response: dict[str, Any]) -> list[dict[str, str]]:
    """Normalize Parallel excerpts into title, URL, and text fields."""
    sources: list[dict[str, str]] = []
    for result in fetch_response.get("results", []):
        url = result.get("url")
        if not isinstance(url, str):
            continue
        excerpts = result.get("excerpts") or []
        if isinstance(excerpts, str):
            excerpts = [excerpts]
        text = "\n".join(excerpt for excerpt in excerpts if isinstance(excerpt, str))
        sources.append({"title": str(result.get("title") or url), "url": url, "text": text})
    return sources


def research_context(page_sources: list[dict[str, str]]) -> str:
    """Format fetched excerpts as context with clickable source links."""
    return "\n\n".join(
        f"## {source['title']}\nSource: {source['url']}\n\n{source['text']}"
        for source in page_sources
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("topic", help="Topic to research")
    parser.add_argument("--source-limit", type=int, default=5, help="Pages to fetch (1-20)")
    args = parser.parse_args()

    workflow = driver.Driver(
        {"source_limit": args.source_limit}, __import__(__name__), adapter=base.DefaultAdapter()
    )
    result = workflow.execute(["research_context"], inputs={"topic": args.topic})
    print(result["research_context"])


if __name__ == "__main__":
    main()
