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

"""Small MCP client used by the Parallel web-research Hamilton example."""

from __future__ import annotations

import asyncio
import json
from typing import Any


class ParallelMCPError(RuntimeError):
    """Raised when the Parallel MCP server cannot serve a request."""


def _error_message(error: BaseException) -> str:
    nested_errors = getattr(error, "exceptions", None)
    if nested_errors:
        return " ".join(_error_message(nested_error) for nested_error in nested_errors)
    return str(error)


def _tool_result_payload(tool_result: Any) -> dict[str, Any]:
    structured_content = getattr(tool_result, "structured_content", None)
    if structured_content is None:
        structured_content = getattr(tool_result, "structuredContent", None)
    if structured_content is not None:
        if hasattr(structured_content, "model_dump"):
            structured_content = structured_content.model_dump()
        if isinstance(structured_content, dict):
            return structured_content

    text_content = "".join(
        content.text for content in tool_result.content if hasattr(content, "text")
    )
    try:
        payload = json.loads(text_content)
    except json.JSONDecodeError as error:
        raise ParallelMCPError("Parallel MCP returned an unexpected response.") from error
    if not isinstance(payload, dict):
        raise ParallelMCPError("Parallel MCP returned an unexpected response.")
    return payload


async def _call_tool_async(
    tool_name: str,
    arguments: dict[str, Any],
    mcp_url: str,
    timeout_seconds: float,
) -> dict[str, Any]:
    try:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client
    except ImportError as error:
        raise ParallelMCPError("Install the example requirements to use Parallel MCP.") from error

    async def call_tool() -> Any:
        async with streamable_http_client(mcp_url) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                return await session.call_tool(tool_name, arguments)

    try:
        tool_result = await asyncio.wait_for(call_tool(), timeout=timeout_seconds)
    except TimeoutError as error:
        raise ParallelMCPError(
            f"Parallel MCP timed out after {timeout_seconds:g} seconds. Please try again."
        ) from error
    except Exception as error:
        raise ParallelMCPError(
            f"Parallel MCP {tool_name} failed: {_error_message(error)}"
        ) from error

    if tool_result.is_error:
        message = "".join(
            content.text for content in tool_result.content if hasattr(content, "text")
        )
        raise ParallelMCPError(f"Parallel MCP {tool_name} failed: {message}")
    return _tool_result_payload(tool_result)


def call_tool(
    tool_name: str,
    arguments: dict[str, Any],
    mcp_url: str,
    timeout_seconds: float,
) -> dict[str, Any]:
    """Call a Parallel MCP tool and return its structured JSON response."""
    return asyncio.run(_call_tool_async(tool_name, arguments, mcp_url, timeout_seconds))
