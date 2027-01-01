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

from unittest.mock import Mock

import pytest
from lsprotocol.types import (
    TEXT_DOCUMENT_COMPLETION,
    TEXT_DOCUMENT_DID_OPEN,
    ClientCapabilities,
    CompletionParams,
    DidOpenTextDocumentParams,
    InitializeParams,
    Position,
    TextDocumentIdentifier,
    TextDocumentItem,
)

from hamilton_lsp.server import HamiltonLanguageServer, register_server_features


@pytest.fixture
def opened_dataflow(monkeypatch):
    server = register_server_features(HamiltonLanguageServer())
    protocol = server.protocol
    list(protocol.lsp_initialize(InitializeParams(capabilities=ClientCapabilities())))
    notify = Mock()
    monkeypatch.setattr(protocol, "notify", notify)
    document = TextDocumentItem(
        uri="file:///dataflow.py",
        language_id="python",
        version=1,
        text="def value() -> int:\n    return 1\n\ndef result(value: int) -> int:\n    return value + 1\n",
    )
    server.workspace.put_text_document(document)
    protocol.fm.features[TEXT_DOCUMENT_DID_OPEN](DidOpenTextDocumentParams(text_document=document))
    return server, document, notify


def test_open_and_rotate_dataflow(opened_dataflow):
    server, document, notify = opened_dataflow
    server.protocol.fm.commands[server.CMD_VIEW_REQUEST]({"rotate": True})

    assert notify.call_count == 2
    for call, direction in zip(notify.call_args_list, ["LR", "TB"], strict=True):
        method, response = call.args
        assert method == server.CMD_VIEW_RESPONSE
        assert response["uri"] == document.uri
        assert "value -> result" in response["dot"]
        assert f"rankdir={direction}" in response["dot"]


def test_completion_suggests_typed_nodes_from_open_document(opened_dataflow):
    server, document, _ = opened_dataflow
    suggestions = server.protocol.fm.features[TEXT_DOCUMENT_COMPLETION](
        CompletionParams(
            text_document=TextDocumentIdentifier(uri=document.uri),
            position=Position(line=3, character=11),
        )
    )
    assert {item.label: item.insert_text for item in suggestions.items} == {
        "value": "value: int",
        "result": "result: int",
    }
