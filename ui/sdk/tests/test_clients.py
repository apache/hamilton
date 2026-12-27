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

import asyncio
import threading
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
import requests

from hamilton_sdk.api.clients import (
    BasicAsynchronousHamiltonClient,
    BasicSynchronousHamiltonClient,
)


def _make_client():
    return BasicAsynchronousHamiltonClient(
        api_key="test-key",
        username="test-user",
        h_api_url="http://localhost:8241",
    )


def _mock_session_with_status(status: int):
    """Build a mocked aiohttp.ClientSession() chain whose response
    .raise_for_status() raises ClientResponseError if status >= 400."""
    response = MagicMock()
    if status >= 400:
        response.raise_for_status.side_effect = aiohttp.ClientResponseError(
            request_info=MagicMock(),
            history=(),
            status=status,
            message=f"HTTP {status}",
        )
    else:
        response.raise_for_status.return_value = None

    put_cm = MagicMock()
    put_cm.__aenter__ = AsyncMock(return_value=response)
    put_cm.__aexit__ = AsyncMock(return_value=False)

    session = MagicMock()
    session.put.return_value = put_cm

    session_cm = MagicMock()
    session_cm.__aenter__ = AsyncMock(return_value=session)
    session_cm.__aexit__ = AsyncMock(return_value=False)
    return session_cm


def test_async_flush_re_raises_on_backend_error():
    """Regression: flush() used to catch requests.HTTPError (the wrong class
    for aiohttp) and swallowed errors via a `# zraise` tombstone. A non-2xx
    response from the backend must now propagate."""

    async def run():
        client = _make_client()
        batch = [{"dag_run_id": 1, "attributes": [], "task_updates": []}]
        with patch("aiohttp.ClientSession", return_value=_mock_session_with_status(500)):
            with pytest.raises(aiohttp.ClientResponseError):
                await client.flush(batch)

    asyncio.run(run())


def test_async_flush_succeeds_on_2xx():
    async def run():
        client = _make_client()
        batch = [{"dag_run_id": 1, "attributes": [], "task_updates": []}]
        with patch("aiohttp.ClientSession", return_value=_mock_session_with_status(200)):
            await client.flush(batch)

    asyncio.run(run())


@pytest.fixture
def sync_client(monkeypatch):
    """Stop the worker before monkeypatch restores the HTTP transport."""
    client = BasicSynchronousHamiltonClient(
        api_key="test-key",
        username="test-user",
        h_api_url="http://localhost:8241",
    )
    yield client
    client.stop()


@pytest.mark.parametrize("failure", [503, requests.exceptions.ConnectionError("dropped")])
def test_sync_worker_continues_after_failed_update(sync_client, monkeypatch, caplog, failure):
    next_update_sent = threading.Event()
    run_ids = []

    def put(url, **kwargs):
        run_id = int(url.rsplit("=", 1)[1])
        run_ids.append(run_id)
        response = requests.Response()
        if run_id == 1:
            if isinstance(failure, Exception):
                raise failure
            response.status_code = failure
        else:
            response.status_code = 200
        if run_id == 4:
            next_update_sent.set()
        return response

    monkeypatch.setattr(requests, "put", put)
    sync_client.max_batch_size = 2

    # Runs 1 and 2 share the first flush. Runs 3 and 4 use a later flush.
    for run_id in (1, 2, 3, 4):
        sync_client.update_tasks(run_id, [], [{"node_name": "task", "status": "SUCCESS"}])

    assert next_update_sent.wait(timeout=2)
    assert sync_client.worker_thread.is_alive()
    assert sorted(run_ids) == [1, 2, 3, 4]
    assert "Failed to update tasks for DAG run 1" in caplog.text


@pytest.mark.parametrize("times_out_again", [False, True])
def test_sync_worker_retries_connect_timeout_once(sync_client, monkeypatch, times_out_again):
    next_update_sent = threading.Event()
    payloads = []

    def put(url, *, json, **kwargs):
        if url.endswith("=1"):
            payloads.append(json)
            if len(payloads) == 1 or times_out_again:
                raise requests.exceptions.ConnectTimeout("connect timed out")
        else:
            next_update_sent.set()
        response = requests.Response()
        response.status_code = 200
        return response

    monkeypatch.setattr(requests, "put", put)
    sync_client.max_batch_size = 1
    sync_client.update_tasks(1, [], [{"node_name": "task", "status": "SUCCESS"}])
    sync_client.update_tasks(2, [], [{"node_name": "another_task", "status": "SUCCESS"}])

    assert next_update_sent.wait(timeout=2)
    assert (
        payloads
        == [
            {"attributes": [], "task_updates": [{"node_name": "task", "status": "SUCCESS"}]},
        ]
        * 2
    )


def test_sync_stop_drains_updates_after_failed_request(sync_client, monkeypatch):
    run_ids = []

    def put(url, **kwargs):
        run_id = int(url.rsplit("=", 1)[1])
        run_ids.append(run_id)
        response = requests.Response()
        response.status_code = 503 if run_id == 1 else 200
        return response

    monkeypatch.setattr(requests, "put", put)
    sync_client.update_tasks(1, [], [{"node_name": "task", "status": "SUCCESS"}])
    sync_client.update_tasks(2, [], [{"node_name": "another_task", "status": "SUCCESS"}])
    sync_client.stop()

    assert not sync_client.worker_thread.is_alive()
    assert sorted(run_ids) == [1, 2]
