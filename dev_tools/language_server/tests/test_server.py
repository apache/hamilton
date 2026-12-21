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

import functools
import linecache
import sys
from pathlib import Path

import pytest
from lsprotocol.types import (
    TEXT_DOCUMENT_DOCUMENT_SYMBOL,
    DocumentSymbolParams,
    Location,
    Position,
    Range,
    SymbolInformation,
    SymbolKind,
    TextDocumentIdentifier,
)

from hamilton import ad_hoc_utils
from hamilton.graph import FunctionGraph
from hamilton.graph_types import HamiltonGraph, HamiltonNode
from hamilton_lsp.server import HamiltonLanguageServer, register_server_features

RESOURCES_DIR = Path(__file__).resolve().parent / "resources"


@pytest.fixture
def load_graph_from_source():
    created_modules: list[str] = []

    def _load(source: str) -> tuple[FunctionGraph, HamiltonGraph]:
        module = ad_hoc_utils.module_from_source(source)
        created_modules.append(module.__name__)
        fn_graph = FunctionGraph.from_modules(module, config={})
        return fn_graph, HamiltonGraph.from_graph(fn_graph)

    yield _load

    for module_name in created_modules:
        sys.modules.pop(module_name, None)
        linecache.cache.pop(module_name, None)


def _request_document_symbols(
    server: HamiltonLanguageServer, uri: str = "file:///dataflow.py"
) -> list[SymbolInformation]:
    handler = server.protocol.fm.features[TEXT_DOCUMENT_DOCUMENT_SYMBOL]
    return handler(DocumentSymbolParams(text_document=TextDocumentIdentifier(uri=uri)))


def test_document_symbols_returns_nodes_and_locations(load_graph_from_source):
    source = (RESOURCES_DIR / "dataflow.py").read_text(encoding="utf-8")
    fn_graph, h_graph = load_graph_from_source(source)

    server = register_server_features(HamiltonLanguageServer())
    server.fn_graph = fn_graph
    server.h_graph = h_graph

    uri = "file:///tests/resources/dataflow.py"
    symbols = _request_document_symbols(server, uri=uri)

    expected_lines = {
        "A": (SymbolKind.Function, 18),
        "B": (SymbolKind.Function, 23),
        "C": (SymbolKind.Function, 28),
        "D": (SymbolKind.Function, 33),
        "external": (SymbolKind.Field, 28),
        "default": (SymbolKind.Field, 33),
    }

    assert {s.name for s in symbols} == set(expected_lines)
    for symbol in symbols:
        expected_kind, expected_line = expected_lines[symbol.name]
        expected_location = Location(
            uri=uri,
            range=Range(
                start=Position(line=expected_line, character=0),
                end=Position(line=expected_line + 1, character=0),
            ),
        )
        assert symbol == SymbolInformation(
            name=symbol.name,
            kind=expected_kind,
            location=expected_location,
            container_name="Hamilton",
        )
        assert server.node_locations[symbol.name] == expected_location


@pytest.mark.parametrize(
    ("source", "expected_symbols"),
    [
        (
            'def normal_node() -> int:\n    return 1\n\nexec("def dynamic_node(normal_node: int) -> int: return normal_node + 1")\n',
            {"normal_node": 0},
        ),
        (
            'exec("def dynamic_only(ext_input: int) -> int: return ext_input + 1")\n',
            {},
        ),
    ],
)
def test_document_symbols_skips_nodes_with_unretrievable_source(
    load_graph_from_source, source, expected_symbols
):
    fn_graph, h_graph = load_graph_from_source(source)

    server = register_server_features(HamiltonLanguageServer())
    server.fn_graph = fn_graph
    server.h_graph = h_graph

    uri = "file:///dynamic.py"
    symbols = _request_document_symbols(server, uri=uri)

    assert {s.name for s in symbols} == set(expected_symbols)
    assert set(server.node_locations) == set(expected_symbols)
    for symbol in symbols:
        expected_line = expected_symbols[symbol.name]
        assert symbol.location == Location(
            uri=uri,
            range=Range(
                start=Position(line=expected_line, character=0),
                end=Position(line=expected_line + 1, character=0),
            ),
        )


@pytest.mark.parametrize(
    "originating_functions",
    [
        None,
        (),
        (len,),
        (functools.partial(lambda x: x, 1),),
    ],
)
def test_document_symbols_skips_nodes_with_missing_or_non_function_origin(
    load_graph_from_source, originating_functions
):
    source = "def valid_node() -> int:\n    return 1\n"
    fn_graph, h_graph = load_graph_from_source(source)
    uninspectable_node = HamiltonNode(
        name="uninspectable",
        type=int,
        tags={},
        is_external_input=False,
        originating_functions=originating_functions,
        documentation=None,
        required_dependencies=set(),
        optional_dependencies=set(),
        optional_dependencies_default_values={},
    )

    server = register_server_features(HamiltonLanguageServer())
    server.fn_graph = fn_graph
    server.h_graph = HamiltonGraph(nodes=[uninspectable_node, *h_graph.nodes])

    uri = "file:///mixed.py"
    symbols = _request_document_symbols(server, uri=uri)

    assert len(symbols) == 1
    assert symbols[0] == SymbolInformation(
        name="valid_node",
        kind=SymbolKind.Function,
        location=Location(
            uri=uri,
            range=Range(
                start=Position(line=0, character=0),
                end=Position(line=1, character=0),
            ),
        ),
        container_name="Hamilton",
    )
    assert set(server.node_locations) == {"valid_node"}
