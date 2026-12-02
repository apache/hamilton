<!--
Licensed to the Apache Software Foundation (ASF) under one
or more contributor license agreements.  See the NOTICE file
distributed with this work for additional information
regarding copyright ownership.  The ASF licenses this file
to you under the Apache License, Version 2.0 (the
"License"); you may not use this file except in compliance
with the License.  You may obtain a copy of the License at

  http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing,
software distributed under the License is distributed on an
"AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
KIND, either express or implied.  See the License for the
specific language governing permissions and limitations
under the License.
-->

# Purpose of this module

Build a reference table from a mix of public HTML pages and text-bearing PDFs. Each record contains the source URL, page title, excerpt and a flag indicating whether more text was available. This works for a PDF even when an HTML parser finds no paragraph elements.

Install the dataflow dependency with `pip install "webrouter>=0.17.0"`. A static installation also needs `apache-hamilton-contrib` containing this module.

```python
from hamilton import driver
from hamilton.contrib.user.yogev_nimble import reference_excerpts

dag = (
    driver.Builder()
    .enable_dynamic_execution(allow_experimental_mode=True)
    .with_modules(reference_excerpts)
    .build()
)
sources = dag.execute(
    ["source_excerpts"],
    inputs={
        "reference_urls": [
            "https://docs.python.org/3/library/pathlib.html",
            "https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf",
        ],
        "max_chars": 500,
    },
)["source_excerpts"]
```

# Configuration Options

`reference_urls` supplies the pages to read. Set `max_chars` to a positive number to change the per-source output limit. The default is 500 characters.

# Limitations

WebRouter sends each URL to Jina Reader without using provider credentials from the environment. Supply only public URLs you intend to send to that service. Availability and extraction quality depend on the source and the reader. An unreadable source fails its branch. The excerpt limit applies to the returned text after retrieval.
