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

"""Check signed artifacts in Apache SVN before promotion and after PyPI publication."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path
from urllib.request import urlopen

if __package__:
    from .verify_apache_artifacts import verified_signer
else:
    from verify_apache_artifacts import verified_signer

SVN = "https://dist.apache.org/repos/dist"
PACKAGES = [
    "apache-hamilton",
    *(f"apache-hamilton-{suffix}" for suffix in ("sdk", "ui", "lsp", "contrib")),
]


def artifact_names(package: str, version: str) -> tuple[str, str, str]:
    base = f"{package.replace('-', '_')}-{version}"
    return (
        f"{package}-{version}-incubating-src.tar.gz",
        f"{base}.tar.gz",
        f"{base}-py3-none-any.whl",
    )


def manifest(directory: Path, package: str, version: str) -> dict:
    """Check the exact file set, digests and signer before using any artifact."""
    artifacts = artifact_names(package, version)
    expected = {name + ext for name in artifacts for ext in ("", ".asc", ".sha512")}
    actual = {p.name for p in directory.iterdir()}
    if actual != expected:
        raise ValueError(f"Unexpected or missing files: {sorted(actual ^ expected)}")
    for path in directory.iterdir():
        if not path.is_file() or path.is_symlink() or not path.stat().st_size:
            raise ValueError(f"Expected a nonempty regular file: {path.name}")
    files = {}
    signers = set()
    for name in artifacts:
        path = directory / name
        with path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha512").hexdigest()
        if (directory / f"{name}.sha512").read_text().strip() != digest:
            raise ValueError(f"SHA512 mismatch for {name}")
        signers.add(verified_signer(path, f"{path}.asc"))
        files[name] = {"sha512": digest, "size": path.stat().st_size}
    if len(signers) != 1:
        raise ValueError("The source, sdist and wheel must have a common signer")
    return {"package": package, "version": version, "signer": signers.pop(), "files": files}


def export(url: str, target: Path, revision: str = "HEAD") -> None:
    """Only already published releases may use the default HEAD."""
    subprocess.run(["svn", "export", "--ignore-externals", f"{url}@{revision}", target], check=True)


def check_tag(source: Path, tag: str) -> str:
    """Match the Git commit recorded by git archive to the RC tag voters reviewed."""
    commit = subprocess.check_output(
        ["git", "rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}"], text=True
    ).strip()
    with tarfile.open(source) as archive:
        if archive.pax_headers.get("comment") != commit:
            raise ValueError(f"Source archive does not match {tag}")
    return commit


def promote(package: str, version: str, rc: str, revision: str, dry_run: bool) -> None:
    source = f"{SVN}/dev/incubator/hamilton/{package}/{version}-RC{rc}"
    destination = f"{SVN}/release/incubator/hamilton/{package}/{version}"
    output = Path("release-dist") / package / version
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / "rc"
        if not re.fullmatch(r"[1-9][0-9]*", revision):
            raise ValueError("Expected the numeric SVN revision from the vote")
        export(source, tree, revision)
        record = manifest(tree, package, version)
        tag = f"{package}-v{version}-incubating-RC{rc}"
        source_name, sdist, wheel = artifact_names(package, version)
        commit = check_tag(tree / source_name, tag)
        record.update(
            rc=rc, tag=tag, commit=commit, source=source, revision=revision, destination=destination
        )
        print(json.dumps(record, indent=2))
        if dry_run:
            return
        receipt = output.with_name(f"{version}.json")
        if output.exists() or receipt.exists():
            raise FileExistsError(f"Local export or receipt already exists for {output}")
        if input("Both votes passed for this RC and signer? Type yes to promote: ") != "yes":
            raise SystemExit("Promotion cancelled")

        # Prepare both files on the target filesystem before the irreversible copy.
        output.parent.mkdir(parents=True, exist_ok=True)
        pending = Path(tempfile.mkdtemp(dir=output.parent, prefix=f".{version}-"))
        try:
            shutil.copytree(tree, pending / version)
            (pending / receipt.name).write_text(json.dumps(record, indent=2) + "\n")
        except OSError:
            shutil.rmtree(pending, ignore_errors=True)
            raise

        try:
            subprocess.run(
                [
                    "svnmucc",
                    "-m",
                    f"Promote {package} {version} RC{rc}",
                    "cp",
                    revision,
                    source,
                    destination,
                ],
                check=True,
            )
        except (OSError, subprocess.CalledProcessError) as error:
            raise RuntimeError(
                f"Check {destination} before retrying. Prepared files retained in {pending}"
            ) from error
        try:
            (pending / version).rename(output)
            (pending / receipt.name).rename(receipt)
            pending.rmdir()
        except OSError as error:
            raise RuntimeError(
                f"Already published to {destination}. Recover the export and receipt "
                f"from {pending} and {output.parent}. Do not promote again."
            ) from error
        print(f"twine upload {output / sdist} {output / wheel}")


def pypi(package: str, version: str) -> dict:
    with urlopen(f"https://pypi.org/pypi/{package}/{version}/json", timeout=30) as response:
        metadata = json.load(response)
    if metadata["info"]["version"] != version or any(f["yanked"] for f in metadata["urls"]):
        raise ValueError(f"Incorrect version or yanked files for {package}")
    return metadata


def verify_pypi(record: dict) -> None:
    """Compare actual downloads to SVN and verify the legacy package's default pin."""
    package, version = record["package"], record["version"]
    _, sdist, wheel = artifact_names(package, version)
    urls = {item["filename"]: item["url"] for item in pypi(package, version)["urls"]}
    if set(urls) != {sdist, wheel}:
        raise ValueError("PyPI file set differs from the approved Python distributions")
    for name, url in urls.items():
        if not url.startswith("https://files.pythonhosted.org/"):
            raise ValueError(f"Unexpected PyPI host for {name}")
        with urlopen(url, timeout=60) as response:
            digest = hashlib.file_digest(response, "sha512").hexdigest()
        if digest != record["files"][name]["sha512"]:
            raise ValueError(f"PyPI differs from SVN for {name}")
    redirect = package.replace("apache-", "sf-", 1)
    legacy = pypi(redirect, version)
    pins = [dep.replace(" ", "") for dep in legacy["info"]["requires_dist"] or [] if ";" not in dep]
    if pins != [f"{package}=={version}"] or not legacy["urls"]:
        raise ValueError(f"{redirect} does not redirect to {package}=={version}")
    print(f"Verified PyPI distributions and the {redirect} redirect")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    for command in ("promote", "verify-pypi", "export-ui"):
        sub = commands.add_parser(command)
        if command != "export-ui":
            sub.add_argument("package", choices=PACKAGES)
        else:
            sub.set_defaults(package="apache-hamilton-ui")
        sub.add_argument("version")
        if command == "promote":
            sub.add_argument("rc")
            sub.add_argument(
                "--revision", required=True, help="SVN revision recorded in both votes"
            )
            sub.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", args.version):
        parser.error("Expected a version such as 1.90.0")
    if args.command == "promote":
        if not args.rc.isdecimal():
            parser.error("Expected an RC number")
        promote(args.package, args.version, args.rc, args.revision, args.dry_run)
        return

    url = f"{SVN}/release/incubator/hamilton/{args.package}/{args.version}"
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / "release"
        export(url, tree)
        record = manifest(tree, args.package, args.version)
        if args.command == "verify-pypi":
            verify_pypi(record)
        else:
            archive = artifact_names(args.package, args.version)[0]
            with tarfile.open(tree / archive) as tar:
                tar.extractall(Path(tmp) / "src", filter="data")
            source = Path(tmp) / "src" / archive.removesuffix(".tar.gz")
            shutil.copytree(source / "ui", "approved-ui", symlinks=True)


if __name__ == "__main__":
    main()
