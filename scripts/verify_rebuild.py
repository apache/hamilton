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

# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "flit==4.2.0",
#   "flit_core==4.2.0",
#   "twine",
# ]
# ///

"""Rebuild the Python distributions from a trusted, signature-verified ASF archive."""

import argparse
import gzip
import hashlib
import os
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

if __package__:
    from .apache_release_helper import PACKAGE_CONFIGS
else:
    from apache_release_helper import PACKAGE_CONFIGS


def sdist_digest(path: Path) -> str:
    """Compare the tar stream independently of gzip headers and compression libraries."""
    with gzip.open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha512").hexdigest()


def wheel_members(path: Path) -> dict[str, str]:
    """Ignore ZIP timestamps and compression, but compare every file including RECORD."""
    members = {}
    with zipfile.ZipFile(path) as archive:
        for entry in archive.infolist():
            if entry.is_dir():
                continue
            if entry.filename in members:
                raise ValueError(f"Duplicate wheel entry: {entry.filename}")
            with archive.open(entry) as stream:
                members[entry.filename] = hashlib.file_digest(stream, "sha256").hexdigest()
    if not members:
        raise ValueError(f"Empty wheel: {path}")
    return members


def compare(expected: Path, rebuilt: Path) -> None:
    """Require identical decompressed tar streams and identical unpacked wheel files."""
    if expected.suffix != ".whl":
        if sdist_digest(expected) != sdist_digest(rebuilt):
            raise ValueError("Rebuilt sdist tar SHA512 differs")
    else:
        before, after = wheel_members(expected), wheel_members(rebuilt)
        changed = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
        if changed:
            raise ValueError(f"Rebuilt wheel differs in {len(changed)} files: {changed[:20]}")
    print(f"Matched {expected.name}")


def verify(package: str, version: str, dist: Path) -> None:
    """Run the build shipped in the official archive outside the checkout."""
    config = PACKAGE_CONFIGS[package]
    prefix = f"{config['name']}-{version}-incubating-src"
    stem = f"{config['name'].replace('-', '_')}-{version}"
    with tempfile.TemporaryDirectory(prefix="hamilton-rebuild-") as temp:
        root = Path(temp) / prefix
        with tarfile.open(dist / f"{prefix}.tar.gz", "r:gz") as source:
            epoch = int(source.getmember(f"{prefix}/scripts/apache_release_helper.py").mtime)
            source.extractall(temp, filter="data")
        env = dict(os.environ, SOURCE_DATE_EPOCH=str(epoch))
        env.pop("PYTHONPATH", None)
        subprocess.run(
            [
                sys.executable,
                "scripts/apache_release_helper.py",
                "--rebuild",
                "--package",
                package,
                version,
                "0",
            ],
            cwd=root,
            env=env,
            check=True,
        )
        output = root / config["working_dir"] / "dist"
        failures = []
        for name in (f"{stem}.tar.gz", f"{stem}-py3-none-any.whl"):
            try:
                compare(dist / name, output / name)
            except (ValueError, OSError, EOFError, zipfile.BadZipFile) as error:
                failures.append(f"{name}: {error}")
        if failures:
            raise ValueError("\n".join(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", choices=PACKAGE_CONFIGS, required=True)
    parser.add_argument("version")
    parser.add_argument("--artifacts-dir", type=Path, default=Path("dist"))
    args = parser.parse_args()
    try:
        verify(args.package, args.version, args.artifacts_dir.resolve())
    except ValueError as error:
        sys.exit(str(error))
