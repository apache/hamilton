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

"""Run unsigned release checks from the repository root on a disposable checkout."""

import argparse
import os
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

from apache_release_helper import PACKAGE_CONFIGS, get_version_from_file


def run(*args, **kwargs):
    subprocess.run([sys.executable, *args], check=True, **kwargs)


def smoke_test(key: str, version: str, wheel: Path) -> None:
    """Exercise a minimal installation before installing CLI extras."""
    with tempfile.TemporaryDirectory() as temp:
        env = Path(temp) / "venv"
        venv.create(env, with_pip=True, symlinks=True)
        python = env / "bin/python"
        script = Path("scripts/ci/smoke_test_package.py").resolve()
        options = {
            "cwd": temp,
            "check": True,
            "env": {**os.environ, "HAMILTON_TELEMETRY_ENABLED": "false"},
        }
        subprocess.run([python, "-Im", "pip", "install", wheel], **options)
        subprocess.run([python, "-Im", "pip", "check"], **options)
        subprocess.run([python, "-I", script, key, version], **options)
        extras = {"hamilton": "cli", "contrib": "contribute"}
        if key in extras:
            subprocess.run([python, "-Im", "pip", "install", f"{wheel}[{extras[key]}]"], **options)
        subprocess.run([python, "-I", script, key, version, "--entry-points"], **options)


def validate(key: str, rat: Path) -> None:
    config = PACKAGE_CONFIGS[key]
    version = get_version_from_file(config)
    dist = (Path(config["working_dir"]) / "dist").resolve()
    name = config["name"].replace("-", "_")
    run("scripts/apache_release_helper.py", "--package", key, version, "0", "--no-sign")
    wheel = dist / f"{name}-{version}-py3-none-any.whl"
    run("-m", "twine", "check", dist / f"{name}-{version}.tar.gz", wheel)
    run("scripts/verify_apache_artifacts.py", "licenses", "--rat-jar", rat, "--artifacts-dir", dist)
    run("scripts/verify_rebuild.py", "--package", key, version, "--artifacts-dir", dist)
    smoke_test(key, version, wheel)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", choices=PACKAGE_CONFIGS)
    parser.add_argument("--rat-jar", type=Path, required=True)
    args = parser.parse_args()
    validate(args.package, args.rat_jar.resolve(strict=True))
