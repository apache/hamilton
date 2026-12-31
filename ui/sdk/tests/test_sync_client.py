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

import datetime
import json
import threading

import pytest
import requests

from hamilton_sdk.api.clients import BasicSynchronousHamiltonClient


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


@pytest.mark.parametrize(
    "failure",
    [
        503,
        requests.exceptions.ConnectionError("dropped"),
        requests.exceptions.ReadTimeout("response timed out"),
    ],
)
def test_sync_worker_continues_after_failed_update(sync_client, monkeypatch, caplog, failure):
    next_update_sent = threading.Event()
    calls = []

    def put(url, *, json, timeout, **kwargs):
        run_id = int(url.rsplit("=", 1)[1])
        calls.append((run_id, json, timeout))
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
    attribute = {"node_name": "task", "attribute_value": {"rows": 3}}
    update = {"node_name": "task", "status": "SUCCESS"}
    for run_id in (1, 2, 3, 4):
        sync_client.update_tasks(run_id, [attribute], [update])

    assert next_update_sent.wait(timeout=5)
    assert sync_client.worker_thread.is_alive()
    assert sorted(run_id for run_id, _, _ in calls) == [1, 2, 3, 4]
    assert [call for call in calls if call[0] == 1] == [
        (1, {"attributes": [attribute], "task_updates": [update]}, (5, 30))
    ]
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


@pytest.mark.parametrize(
    ("item", "error_message"),
    [
        (
            {"dag_run_id": 1, "attributes": [{"attribute_value": {}}], "task_updates": []},
            "Failed to update tasks for DAG run 1",
        ),
        (
            {"attributes": [], "task_updates": []},
            "Failed to group a task update by DAG run",
        ),
    ],
)
def test_sync_worker_survives_malformed_batch_item(
    sync_client, monkeypatch, caplog, item, error_message
):
    sent = threading.Event()

    def send(session, request, **kwargs):
        assert request.url.endswith("=2")
        sent.set()
        response = requests.Response()
        response.status_code = 200
        return response

    monkeypatch.setattr(requests.Session, "send", send)
    sync_client.max_batch_size = 2
    sync_client.data_queue.put(item)
    sync_client.update_tasks(2, [], [{"node_name": "valid"}])

    assert sent.wait(timeout=5)
    assert sync_client.worker_thread.is_alive()
    assert error_message in caplog.text


@pytest.mark.parametrize("key", [datetime.date(2026, 1, 1), ("group", "row")])
def test_sync_worker_survives_request_serialization_error(sync_client, monkeypatch, caplog, key):
    sent = threading.Event()
    run_ids = []

    def send(session, request, **kwargs):
        run_ids.append(int(request.url.rsplit("=", 1)[1]))
        if run_ids[-1] == 4:
            sent.set()
        response = requests.Response()
        response.status_code = 200
        return response

    # Stub delivery only so Requests still serializes the payload.
    monkeypatch.setattr(requests.Session, "send", send)
    sync_client.max_batch_size = 2
    sync_client.update_tasks(1, [{"node_name": "task", "attribute_value": {key: 3}}], [])
    for run_id in (2, 3, 4):
        sync_client.update_tasks(run_id, [], [{"node_name": "task", "status": "SUCCESS"}])

    assert sent.wait(timeout=5)
    assert sync_client.worker_thread.is_alive()
    assert run_ids == [2, 3, 4]
    assert "Failed to update tasks for DAG run 1" in caplog.text
    assert "TypeError" in caplog.text


def test_sync_direct_flush_raises_serialization_error(sync_client):
    batch = [
        {
            "dag_run_id": 1,
            "attributes": [{"node_name": "task", "attribute_value": {("group", "row"): 3}}],
            "task_updates": [],
        }
    ]
    with pytest.raises(TypeError, match="keys must be"):
        sync_client.flush(batch)


@pytest.mark.parametrize("failure", ["http", "serialization"])
def test_sync_stop_batches_pending_updates_after_failed_request(
    sync_client, monkeypatch, caplog, failure
):
    first_put_started = threading.Event()
    release_worker = threading.Event()
    sent = []

    def send(session, request, **kwargs):
        run_id = int(request.url.rsplit("=", 1)[1])
        sent.append((run_id, json.loads(request.body)))
        if run_id == 1:
            first_put_started.set()
            assert release_worker.wait(timeout=5)
        else:
            assert not sync_client.worker_thread.is_alive()
        response = requests.Response()
        response.status_code = 503 if run_id == 2 else 200
        return response

    queue_put = sync_client.data_queue.put

    def put_and_signal(item):
        queue_put(item)
        if item is None:
            release_worker.set()

    monkeypatch.setattr(requests.Session, "send", send)
    monkeypatch.setattr(sync_client.data_queue, "put", put_and_signal)
    sync_client.max_batch_size = 1
    sync_client.update_tasks(1, [], [{"node_name": "in_flight"}])
    assert first_put_started.wait(timeout=5)

    # The worker is still blocked when stop() starts. It cannot consume these items.
    attributes = (
        [{"node_name": "bad", "attribute_value": {("group", "row"): 3}}]
        if failure == "serialization"
        else []
    )
    sync_client.update_tasks(2, attributes, [{"node_name": "bad"}])
    sync_client.update_tasks(3, [], [{"node_name": "first"}])
    sync_client.update_tasks(3, [], [{"node_name": "second"}])
    sync_client.stop()

    assert not sync_client.worker_thread.is_alive()
    expected_run_ids = [1, 3] if failure == "serialization" else [1, 2, 3]
    assert [run_id for run_id, _ in sent] == expected_run_ids
    assert sent[-1][1]["task_updates"] == [{"node_name": "first"}, {"node_name": "second"}]
    assert "Failed to update tasks for DAG run 2" in caplog.text
