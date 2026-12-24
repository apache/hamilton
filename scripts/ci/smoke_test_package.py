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

"""Run with isolated Python in a clean wheel installation outside the source tree."""

import argparse
import importlib.metadata
import importlib.resources
import subprocess
import sys
from pathlib import Path


def smoke(key: str, version: str, entry_points: bool) -> None:
    name = "apache-hamilton" if key == "hamilton" else f"apache-hamilton-{key}"
    dist = importlib.metadata.distribution(name)
    assert dist.version == version, (name, dist.version, version)
    if entry_points:
        for point in dist.entry_points:
            if point.group == "console_scripts":
                assert callable(point.load()), point
        if key in ("hamilton", "sdk"):
            command = "hamilton" if key == "hamilton" else "hamilton-sdk"
            subprocess.run(
                [Path(sys.executable).with_name(command), "--help"], check=True, timeout=60
            )
        return

    if key == "hamilton":
        from hamilton import ad_hoc_utils, driver

        def total(x: int, y: int) -> int:
            return x + y

        module = ad_hoc_utils.create_temporary_module(total)
        dag = driver.Builder().with_modules(module).build()
        assert dag.execute(["total"], inputs={"x": 2, "y": 3})["total"] == 5
    elif key == "sdk":
        from hamilton_sdk.adapters import HamiltonTracker

        assert callable(HamiltonTracker)
    elif key == "ui":
        assets = importlib.resources.files("hamilton_ui") / "build"
        assert "<html" in (assets / "index.html").read_text().lower()
        assert any(p.name.endswith(".js") for p in (assets / "assets").iterdir())
    elif key == "contrib":
        from hamilton.contrib.version import VERSION

        assert ".".join(map(str, VERSION)) == version
    elif key == "lsp":
        from hamilton_lsp.server import HamiltonLanguageServer, register_server_features

        register_server_features(HamiltonLanguageServer())
    else:
        raise ValueError(key)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("key")
    parser.add_argument("version")
    parser.add_argument("--entry-points", action="store_true")
    args = parser.parse_args()
    smoke(args.key, args.version, args.entry_points)
