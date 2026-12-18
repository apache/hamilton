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

import pytest

from hamilton import ad_hoc_utils, async_driver
from hamilton.lifecycle.base import (
    BasePostGraphExecuteAsync,
    BasePostNodeExecuteAsync,
    BasePreNodeExecuteAsync,
)


class LifecycleRecorder(BasePostGraphExecuteAsync, BasePostNodeExecuteAsync):
    def __init__(self):
        self.nodes = []
        self.graphs = []

    async def post_node_execute(self, **kwargs):
        self.nodes.append(kwargs)

    async def post_graph_execute(self, **kwargs):
        self.graphs.append(kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["success", "failure", "cancel", "timeout"])
async def test_async_lifecycle_reports_node_outcome(outcome):
    started = asyncio.Event()
    release = asyncio.Event()
    cleaned_up = False
    failure = ValueError("tool failed")

    async def tool_call() -> str:
        nonlocal cleaned_up
        started.set()
        try:
            if outcome == "failure":
                raise failure
            if outcome in ("cancel", "timeout"):
                await release.wait()
            return "complete"
        finally:
            cleaned_up = True

    recorder = LifecycleRecorder()
    dr = (
        await async_driver.Builder()
        .with_modules(ad_hoc_utils.create_temporary_module(tool_call))
        .with_adapters(recorder)
        .build()
    )
    task = asyncio.create_task(dr.execute(["tool_call"]))
    await asyncio.wait_for(started.wait(), timeout=5)
    error = None
    if outcome == "success":
        assert await task == {"tool_call": "complete"}
    elif outcome == "failure":
        with pytest.raises(ValueError) as raised:
            await task
        assert raised.value is failure
        error = failure
    elif outcome == "cancel":
        task.cancel("agent stopped")
        with pytest.raises(asyncio.CancelledError) as raised:
            await task
        assert raised.value.args == ("agent stopped",)
        error = raised.value
    else:
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0):
                await task
        error = recorder.nodes[0]["error"]
        assert isinstance(error, asyncio.CancelledError)

    assert cleaned_up
    assert len(recorder.nodes) == len(recorder.graphs) == 1
    for recorded in [recorder.nodes[0], recorder.graphs[0]]:
        assert recorded["success"] is (outcome == "success")
        assert recorded["error"] is error
    assert recorder.nodes[0]["result"] == ("complete" if outcome == "success" else None)
    assert recorder.graphs[0]["results"] == (
        {"tool_call": "complete"} if outcome == "success" else None
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [False, True])
async def test_async_pre_node_failure_does_not_call_post_node(cancel):
    started = asyncio.Event()
    node_called = False
    failure = ValueError("hook failed")

    class BlockingPreNode(LifecycleRecorder, BasePreNodeExecuteAsync):
        async def pre_node_execute(self, **kwargs):
            started.set()
            if cancel:
                await asyncio.Event().wait()
            raise failure

    async def tool_call() -> str:
        nonlocal node_called
        node_called = True
        return "complete"

    recorder = BlockingPreNode()
    dr = (
        await async_driver.Builder()
        .with_modules(ad_hoc_utils.create_temporary_module(tool_call))
        .with_adapters(recorder)
        .build()
    )
    task = asyncio.create_task(dr.execute(["tool_call"]))
    await asyncio.wait_for(started.wait(), timeout=5)
    if cancel:
        task.cancel("agent stopped")
        with pytest.raises(asyncio.CancelledError) as raised:
            await task
        error = raised.value
    else:
        with pytest.raises(ValueError) as raised:
            await task
        assert raised.value is failure
        error = failure

    assert not node_called
    assert recorder.nodes == []
    assert len(recorder.graphs) == 1
    assert recorder.graphs[0]["success"] is False
    assert recorder.graphs[0]["error"] is error
