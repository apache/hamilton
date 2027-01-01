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

import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from hamilton.contrib.user.yogev_nimble import reference_excerpts


def test_bounded_excerpts_preserve_each_source(monkeypatch):
    urls = ["https://example.org/a", "https://example.org/b.pdf"]
    factory = MagicMock()
    router = factory.return_value.__enter__.return_value

    def extract(url, *, provider, data_apis, timeout):
        assert provider == "jina" and not data_apis and timeout > 0
        doc = SimpleNamespace(url=url, title="Reference", content="source text", status_code=200)
        return SimpleNamespace(documents=[doc])

    router.extract.side_effect = extract
    monkeypatch.setitem(sys.modules, "web_router", SimpleNamespace(WebRouter=factory))
    rows = reference_excerpts.source_excerpts(
        [
            reference_excerpts.source_excerpt(url, 6)
            for url in reference_excerpts.reference_url(urls)
        ]
    )
    assert rows == [
        {"url": url, "title": "Reference", "excerpt": "source", "truncated": True} for url in urls
    ]
    assert all(call.kwargs == {"use_environment": False} for call in factory.call_args_list)
    assert factory.return_value.__exit__.call_count == len(urls)


@pytest.mark.parametrize("http_status,text", [(200, "  "), (404, "Not found")])
def test_unreadable_source_fails_its_branch(monkeypatch, http_status, text):
    factory = MagicMock()
    doc = SimpleNamespace(content=text, status_code=http_status)
    factory.return_value.__enter__.return_value.extract.return_value.documents = [doc]
    monkeypatch.setitem(sys.modules, "web_router", SimpleNamespace(WebRouter=factory))
    with pytest.raises(ValueError, match="No readable text"):
        reference_excerpts.source_excerpt("https://example.org/a")


def test_invalid_output_limit_fails_before_retrieval():
    with pytest.raises(ValueError, match="max_chars"):
        reference_excerpts.source_excerpt("https://example.org/a", 0)
