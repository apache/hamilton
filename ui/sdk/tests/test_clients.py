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
import contextlib
import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from hamilton_sdk.api.clients import BasicAsynchronousHamiltonClient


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


def test_async_worker_survives_failed_periodic_flush(caplog):
    """A periodic flush that raises must not kill the worker task: the failed
    batch is dropped and logged, and updates queued afterwards are still sent."""

    async def run():
        client = _make_client()
        client.max_batch_size = 1
        sent = []
        attempts = 0

        async def flaky_flush(batch):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise aiohttp.ClientResponseError(
                    request_info=MagicMock(), history=(), status=500, message="HTTP 500"
                )
            sent.extend(batch)

        client.flush = flaky_flush
        worker = asyncio.create_task(client.worker())
        try:
            await client.data_queue.put(
                {"dag_run_id": 1, "attributes": [], "task_updates": [{"node_name": "lost"}]}
            )
            await client.data_queue.put(
                {"dag_run_id": 1, "attributes": [], "task_updates": [{"node_name": "sent"}]}
            )

            async def wait_for_sent():
                while not sent:
                    await asyncio.sleep(0.001)

            await asyncio.wait_for(wait_for_sent(), timeout=5)
            assert not worker.done()
            assert [u["node_name"] for item in sent for u in item["task_updates"]] == ["sent"]
            assert "keeping the worker alive" in caplog.text
        finally:
            worker.cancel()
            with pytest.raises(asyncio.CancelledError):
                await worker

    asyncio.run(run())


class FakeBackend:
    """Records the requests that end a run, and the bulk updates, in the order they arrive."""

    def __init__(self):
        self.events = []
        self.run_end_times = []
        self.failing_dag_run_ids = set()
        self.can_respond = asyncio.Event()
        self.can_respond.set()

    async def bulk_update(self, request):
        dag_run_id = int(request.query["dag_run_id"])
        updates = [u["node_name"] for u in (await request.json())["task_updates"]]
        await self.can_respond.wait()
        if dag_run_id in self.failing_dag_run_ids:
            return web.Response(status=500)
        self.events.append((dag_run_id, updates))
        return web.Response()

    async def end_run(self, request):
        self.events.append((int(request.match_info["dag_run_id"]), "end"))
        self.run_end_times.append((await request.json())["run_end_time"])
        return web.Response()


@contextlib.asynccontextmanager
async def _client_and_backend():
    backend = FakeBackend()
    app = web.Application()
    app.router.add_put("/api/v1/dag_runs_bulk", backend.bulk_update)
    app.router.add_put("/api/v1/dag_runs/{dag_run_id}/", backend.end_run)
    async with TestServer(app) as server:
        client = BasicAsynchronousHamiltonClient(
            api_key="test-key", username="test-user", h_api_url=str(server.make_url("")).rstrip("/")
        )
        yield client, backend


async def _update(client, dag_run_id, node_name):
    await client.update_tasks(dag_run_id, [], [{"node_name": node_name}])


async def _wait_until(condition):
    async def poll():
        while not condition():
            await asyncio.sleep(0.001)

    await asyncio.wait_for(poll(), timeout=5)


def test_async_run_end_sends_pending_updates_first():
    """Covers both the updates the worker has batched and the ones it has yet to pick up."""

    async def run():
        async with _client_and_backend() as (client, backend):
            await client.ainit()
            await _update(client, 1, "batched")
            await _wait_until(client.data_queue.empty)
            await _update(client, 1, "queued")
            await client.log_dag_run_end(1, "SUCCESS")
            assert backend.events == [(1, ["batched", "queued"]), (1, "end")]

    asyncio.run(run())


def test_async_run_end_time_excludes_the_wait_for_pending_updates():
    finished_at = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)

    async def run():
        async with _client_and_backend() as (client, backend):
            await client.ainit()
            await _update(client, 1, "a")
            with patch("hamilton_sdk.api.clients.datetime") as clock:
                # Sending the updates moves the clock forward by 5 seconds.
                clock.datetime.now.side_effect = lambda tz: (
                    finished_at + datetime.timedelta(seconds=5 * len(backend.events))
                )
                await client.log_dag_run_end(1, "SUCCESS")
            assert backend.events == [(1, ["a"]), (1, "end")]
            assert backend.run_end_times == [finished_at.isoformat()]

    asyncio.run(run())


@pytest.mark.parametrize("worker_state", ["never started", "cancelled", "failed"])
def test_async_run_end_sends_pending_updates_without_a_running_worker(worker_state):
    async def run():
        async with _client_and_backend() as (client, backend):
            if worker_state != "never started":
                await client.ainit()
            if worker_state == "cancelled":
                await _update(client, 1, "batched")
                await _wait_until(lambda: client.batch)
                client.worker_task.cancel()
            elif worker_state == "failed":
                backend.failing_dag_run_ids = {1}
                client.max_batch_size = 1
                await _update(client, 1, "lost")
                with pytest.raises(aiohttp.ClientResponseError):
                    await client.worker_task
                backend.failing_dag_run_ids = set()
                client.max_batch_size = 100
            await _update(client, 1, "queued")
            await client.log_dag_run_end(1, "SUCCESS")
            batched = ["batched"] if worker_state == "cancelled" else []
            assert backend.events == [(1, batched + ["queued"]), (1, "end")]

    asyncio.run(run())


def test_async_run_end_does_not_affect_the_updates_of_other_runs():
    """Run 1 fails to send its updates, which neither stops it from ending nor affects run 2."""

    async def run():
        async with _client_and_backend() as (client, backend):
            backend.failing_dag_run_ids = {1}
            await client.ainit()
            await _update(client, 1, "a")
            await _update(client, 2, "b")
            await client.log_dag_run_end(1, "SUCCESS")
            assert backend.events == [(1, "end")]
            await _update(client, 2, "c")
            await client.log_dag_run_end(2, "SUCCESS")
            assert backend.events == [(1, "end"), (2, ["b", "c"]), (2, "end")]

    asyncio.run(run())


def test_async_concurrent_run_ends_send_each_update_once():
    async def run():
        async with _client_and_backend() as (client, backend):
            await client.ainit()

            async def one_run(dag_run_id):
                for i in range(3):
                    await _update(client, dag_run_id, f"node_{i}")
                    await asyncio.sleep(0)
                await client.log_dag_run_end(dag_run_id, "SUCCESS")

            await asyncio.gather(*(one_run(i) for i in range(5)))
            for i in range(5):
                events = [e for run_id, e in backend.events if run_id == i]
                assert events == [["node_0", "node_1", "node_2"], "end"]

    asyncio.run(run())


def test_async_run_end_gives_up_on_a_slow_backend(caplog):
    """The run ends anyway, and the request that was in flight is neither dropped nor resent."""

    async def run():
        async with _client_and_backend() as (client, backend):
            backend.can_respond.clear()
            client.flush_timeout = 0.05
            await client.ainit()
            await _update(client, 1, "a")
            await client.log_dag_run_end(1, "SUCCESS")
            assert backend.events == [(1, "end")]
            assert "Timed out after 0.05s" in caplog.text
            backend.can_respond.set()
            await _wait_until(lambda: len(backend.events) > 1)
            client.flush_timeout = 5
            await client.log_dag_run_end(1, "SUCCESS")
            assert backend.events == [(1, "end"), (1, ["a"]), (1, "end")]

    asyncio.run(run())


def test_async_worker_flushes_and_exits_on_none():
    async def run():
        async with _client_and_backend() as (client, backend):
            await _update(client, 1, "a")
            await client.data_queue.put(None)
            await asyncio.wait_for(client.worker(), timeout=5)
            assert backend.events == [(1, ["a"])]

    asyncio.run(run())
