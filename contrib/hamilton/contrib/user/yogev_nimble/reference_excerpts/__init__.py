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

"""Collect bounded excerpts from a set of public HTML or PDF references."""

from hamilton.htypes import Collect, Parallelizable


def reference_url(reference_urls: list[str]) -> Parallelizable[str]:
    """Create one branch per public reference URL supplied by the caller."""
    yield from reference_urls


def source_excerpt(reference_url: str, max_chars: int = 500) -> dict:
    """Read a reference and retain its URL, title and at most max_chars characters."""
    if max_chars < 1:
        raise ValueError("max_chars must be positive")
    from web_router import WebRouter

    with WebRouter(use_environment=False) as router:
        response = router.extract(reference_url, provider="jina", data_apis=False, timeout=30)
    for page in response.documents:
        if page.content.strip() and (page.status_code is None or page.status_code < 400):
            return {
                "url": page.url or reference_url,
                "title": page.title,
                "excerpt": page.content[:max_chars],
                "truncated": len(page.content) > max_chars,
            }
    raise ValueError(f"No readable text for {reference_url}")


def source_excerpts(source_excerpt: Collect[dict]) -> list[dict]:
    """Collect source records for downstream nodes after all references have been read."""
    return list(source_excerpt)
