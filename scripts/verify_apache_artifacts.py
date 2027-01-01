#!/usr/bin/env python3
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

"""
Apache Artifacts Verification Script

Comprehensive verification tool for Apache release artifacts.
Checks signatures, checksums, licenses, and archive integrity.

Usage:
    # List contents of an artifact
    uv run --no-project python scripts/verify_apache_artifacts.py list-contents dist/apache-hamilton-0.41.0-incubating-src.tar.gz

    # Verify signatures and checksums
    uv run --no-project python scripts/verify_apache_artifacts.py signatures

    # Verify licenses with Apache RAT
    uv run --no-project python scripts/verify_apache_artifacts.py licenses --rat-jar path/to/apache-rat.jar

    # Verify everything
    uv run --no-project python scripts/verify_apache_artifacts.py all --rat-jar path/to/apache-rat.jar

    # Specify custom artifacts directory
    uv run --no-project python scripts/verify_apache_artifacts.py signatures --artifacts-dir /path/to/dist
"""

import argparse
import glob
import hashlib
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

# Configuration
PROJECT_SHORT_NAME = "hamilton"


def _fail(message: str) -> None:
    """Print error message and exit."""
    print(f"\n❌ {message}")
    sys.exit(1)


def _print_section(title: str) -> None:
    """Print formatted section header."""
    print("\n" + "=" * 80)
    print(f"  {title}")
    print("=" * 80 + "\n")


# ============================================================================
# Signature and Checksum Verification
# ============================================================================


def verified_signer(artifact_path, signature_path) -> str:
    """Return the signing fingerprint. A revoked key can still emit VALIDSIG."""
    status = subprocess.check_output(
        ["gpg", "--batch", "--status-fd=1", "--verify", signature_path, artifact_path], text=True
    )
    if re.search(r"^\[GNUPG:\] REVKEYSIG ", status, re.MULTILINE):
        raise ValueError(f"Signature from a revoked key for {artifact_path}")
    matches = re.findall(r"^\[GNUPG:\] VALIDSIG ([A-F0-9]+) ", status, re.MULTILINE)
    if len(matches) != 1:
        raise ValueError(f"Expected one valid GPG signature for {artifact_path}")
    return matches[0]


def _verify_artifact_signature(artifact_path: str, signature_path: str) -> bool:
    """Verify GPG signature of artifact."""
    print(f"  Verifying GPG signature: {os.path.basename(signature_path)}")

    if not os.path.exists(signature_path):
        print("    ✗ Signature file not found")
        return False

    try:
        fingerprint = verified_signer(artifact_path, signature_path)
    except (subprocess.CalledProcessError, ValueError) as error:
        print(f"    ✗ GPG signature verification failed: {error}")
        return False
    print(f"    ✓ GPG signature is valid ({fingerprint})")
    return True


def _verify_artifact_checksum(artifact_path: str, checksum_path: str) -> bool:
    """Verify SHA512 checksum of artifact."""
    print(f"  Verifying SHA512 checksum: {os.path.basename(checksum_path)}")

    if not os.path.exists(checksum_path):
        print("    ✗ Checksum file not found")
        return False

    # Read expected checksum
    with open(checksum_path, "r", encoding="utf-8") as f:
        expected_checksum = f.read().strip().split()[0]

    # Calculate actual checksum
    sha512_hash = hashlib.sha512()
    with open(artifact_path, "rb") as f:
        while chunk := f.read(65536):
            sha512_hash.update(chunk)

    actual_checksum = sha512_hash.hexdigest()

    if actual_checksum == expected_checksum:
        print("    ✓ SHA512 checksum is valid")
        return True
    else:
        print("    ✗ SHA512 checksum mismatch!")
        print(f"    Expected: {expected_checksum}")
        print(f"    Actual:   {actual_checksum}")
        return False


def _verify_tar_gz_readable(artifact_path: str) -> bool:
    """Verify tar.gz archive can be read and contains files."""
    print(f"  Checking archive readability: {os.path.basename(artifact_path)}")

    try:
        with tarfile.open(artifact_path, "r:gz") as tar:
            members = tar.getmembers()

            if len(members) == 0:
                print("    ✗ Archive is empty (no files)")
                return False

            print(f"    ✓ Archive is readable and contains {len(members)} files")
            return True
    except tarfile.TarError as e:
        print(f"    ✗ Archive is corrupted or unreadable: {e}")
        return False
    except Exception as e:
        print(f"    ✗ Error reading archive: {e}")
        return False


def _verify_wheel_readable(wheel_path: str) -> bool:
    """Verify wheel can be read and contains expected structure."""
    print(f"  Checking wheel readability: {os.path.basename(wheel_path)}")

    try:
        with zipfile.ZipFile(wheel_path, "r") as whl:
            file_list = whl.namelist()

            if len(file_list) == 0:
                print("    ✗ Wheel is empty (no files)")
                return False

            # Check for metadata
            metadata_files = [f for f in file_list if "METADATA" in f or "WHEEL" in f]
            if not metadata_files:
                print("    ✗ Wheel missing required metadata files")
                return False

            print(f"    ✓ Wheel is readable and contains {len(file_list)} files")
            return True
    except zipfile.BadZipFile:
        print("    ✗ Wheel is corrupted or not a valid ZIP file")
        return False
    except Exception as e:
        print(f"    ✗ Error reading wheel: {e}")
        return False


def _verify_artifact_exists(artifact_path: str, min_size: int = 1000) -> bool:
    """Verify artifact exists and has reasonable size."""
    if not os.path.exists(artifact_path):
        print(f"  ✗ Artifact not found: {os.path.basename(artifact_path)}")
        return False

    file_size = os.path.getsize(artifact_path)
    if file_size < min_size:
        print(
            f"  ✗ Artifact is suspiciously small ({file_size} bytes): {os.path.basename(artifact_path)}"
        )
        return False

    print(f"  ✓ Artifact exists: {os.path.basename(artifact_path)} ({file_size:,} bytes)")
    return True


def verify_signatures(artifacts_dir: str) -> bool:
    """Verify all signatures and checksums in artifacts directory."""
    _print_section("Verifying Signatures and Checksums")

    if not os.path.exists(artifacts_dir):
        _fail(f"Artifacts directory not found: {artifacts_dir}")

    # Ignore generated RAT reports, KEYS and signature/checksum sidecars.
    all_files = [
        f for f in os.listdir(artifacts_dir) if os.path.isfile(os.path.join(artifacts_dir, f))
    ]
    artifacts = [f for f in all_files if f.endswith((".tar.gz", ".whl"))]

    if not artifacts:
        print(f"⚠️  No artifacts found in {artifacts_dir}")
        return False

    print(f"Found {len(artifacts)} artifact(s) to verify:\n")

    all_valid = True
    for artifact_name in artifacts:
        artifact_path = os.path.join(artifacts_dir, artifact_name)

        print(f"Verifying: {artifact_name}")
        print("-" * 80)

        # Check existence and size
        if not _verify_artifact_exists(artifact_path):
            all_valid = False
            continue

        # Verify signature
        signature_path = f"{artifact_path}.asc"
        if not _verify_artifact_signature(artifact_path, signature_path):
            all_valid = False

        # Verify checksum
        checksum_path = f"{artifact_path}.sha512"
        if not _verify_artifact_checksum(artifact_path, checksum_path):
            all_valid = False

        # Verify archive/wheel structure
        if artifact_name.endswith(".tar.gz"):
            if not _verify_tar_gz_readable(artifact_path):
                all_valid = False
        elif artifact_name.endswith(".whl"):
            if not _verify_wheel_readable(artifact_path):
                all_valid = False

        print()

    return all_valid


# ============================================================================
# License Verification (Apache RAT)
# ============================================================================


ROOT = Path(__file__).resolve().parents[1]
RAT_SHA256 = "fe513ddd10cdc07e965ba430f2c093d8745ff24a0fb54efe0933653752c53301"


# RAT-582: RAT 0.18 classifies scripts as binary and skips header checks.
_SCRIPT_HEADER = re.compile(
    rb"(?im)^[ \t]*(?:#|::|@?rem\b)[ \t]*"
    rb"(?:Licensed to the Apache Software Foundation\b|SPDX-License-Identifier:[ \t]*Apache-2\.0[ \t]*\r?$)"
)


def _check_script_headers(source: Path, root: ET.Element) -> bool:
    # Limit the fallback to reported files so RAT exclusions still apply.
    binaries = {
        item.get("name", "").lstrip("/") for item in root.findall("resource[@type='BINARY']")
    }
    valid = True
    for path in source.rglob("*"):
        name = path.relative_to(source).as_posix()
        if name not in binaries or path.is_symlink() or not path.is_file():
            continue
        with path.open("rb") as script:
            header = script.read(4096)
        if path.suffix.lower() not in (".sh", ".bat") and not header.startswith(b"#!"):
            continue
        if not _SCRIPT_HEADER.search(header):
            print(f"  Missing header: {name}")
            valid = False
    return valid


def _check_rat_report(source: Path, report: Path, report_only: bool) -> bool:
    """Reject incomplete reports even when diagnostics-only mode was requested."""
    root = ET.parse(report).getroot()
    standard = root.findall("resource[@type='STANDARD']")
    if root.tag != "rat-report" or not standard:
        raise ValueError(f"No source files scanned in {report}")
    issues = []
    for resource in standard:
        licenses = resource.findall("license")
        if not licenses or any(x.get("approval") not in ("true", "false") for x in licenses):
            raise ValueError(f"Missing RAT approval status in {report}")
        if any(x.get("approval") == "false" for x in licenses):
            issues.append(resource.get("name"))
    print(f"{report}: {len(standard)} source files, {len(issues)} unapproved")
    for name in issues:
        print(f"  Unapproved: {name}")
    scripts_valid = _check_script_headers(source, root)
    return report_only or (not issues and scripts_valid)


def _scan_source(source: Path, jar: Path, report: Path, report_only: bool) -> bool:
    # Let Python report the offending paths. JVM errors must always fail, even
    # if RAT wrote a partial report or --report-only was requested.
    command = [
        "java",
        "-jar",
        str(jar),
        "--counter-max",
        "UNAPPROVED:-1",
        "--output-style",
        "xml",
        "--output-file",
        str(report),
        "--input-exclude-file",
        str(ROOT / ".rat-excludes"),
        "--",
        str(source),
    ]
    report.unlink(missing_ok=True)
    result = subprocess.run(command, capture_output=True, text=True)
    log = result.stdout + result.stderr
    if result.returncode or "ERROR:" in log:
        raise ValueError(f"RAT failed for {source.name} (status {result.returncode}): {log}")
    return _check_rat_report(source, report, report_only)


def _check_legal_files(
    package: Path,
    read_file,
    *,
    archive: str,
    prefix: Path = Path("."),
    license_name: str = "LICENSE",
) -> None:
    """Compare the three standard legal files against their release inputs."""
    for name in (license_name, "NOTICE", "DISCLAIMER"):
        reference = package / name
        if name == "LICENSE" and (package / "LICENSE-python").is_file():
            reference = package / "LICENSE-python"
        member = (prefix / name).as_posix()
        if read_file(member) != reference.read_bytes():
            raise ValueError(f"{archive}: {member} does not match {reference}")


def _verify_wheel_licenses(wheel: Path, package: Path, prefix: str) -> None:
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()

        def read_file(name: str) -> bytes:
            member = f"{prefix}.dist-info/licenses/{name}"
            if names.count(member) != 1:
                raise ValueError(f"{wheel.name}: expected exactly one {member}")
            return archive.read(member)

        license_name = "LICENSE-wheel" if (package / "LICENSE-wheel").is_file() else "LICENSE"
        _check_legal_files(package, read_file, archive=wheel.name, license_name=license_name)


def verify_licenses(artifacts_dir: str, rat_jar_path: str, report_only: bool = False) -> bool:
    """Check official source, PyPI sdist and wheel from a single package release."""
    if __package__:
        from .apache_release_helper import PACKAGE_CONFIGS
    else:
        from apache_release_helper import PACKAGE_CONFIGS

    directory = Path(artifacts_dir).resolve()
    jar = Path(rat_jar_path).resolve()
    if hashlib.sha256(jar.read_bytes()).hexdigest() != RAT_SHA256:
        raise ValueError("Expected the official Apache RAT 0.18 JAR (SHA256 mismatch)")
    sources = list(directory.glob("*-incubating-src.tar.gz"))
    if len(sources) != 1:
        raise ValueError(f"Expected one Apache source archive in {directory}")
    source = sources[0]
    name, version = source.name.removesuffix("-incubating-src.tar.gz").rsplit("-", 1)
    packages = {config["name"]: ROOT / config["working_dir"] for config in PACKAGE_CONFIGS.values()}
    if name not in packages:
        raise ValueError(f"Unknown package: {name}")
    package = packages[name]
    prefix = f"{name.replace('-', '_')}-{version}"
    sdist = directory / f"{prefix}.tar.gz"
    wheel = directory / f"{prefix}-py3-none-any.whl"
    if set(directory.glob("*.tar.gz")) != {source, sdist} or set(directory.glob("*.whl")) != {
        wheel
    }:
        raise ValueError(f"Expected exactly {source.name}, {sdist.name} and {wheel.name}")
    _verify_wheel_licenses(wheel, package, prefix)
    valid = True
    for path in (source, sdist):
        with tempfile.TemporaryDirectory() as tmp, tarfile.open(path, "r:gz") as archive:
            archive.extractall(tmp, filter="data")
            entries = list(Path(tmp).iterdir())
            if len(entries) != 1 or not entries[0].is_dir() or entries[0].is_symlink():
                raise ValueError(f"Expected one top-level directory in {path.name}")
            tree = entries[0]

            def read_file(member: str | Path, tree=tree, path=path) -> bytes:
                if (tree / member).is_symlink() or not (tree / member).is_file():
                    raise ValueError(f"{path.name}: missing regular file {member}")
                return (tree / member).read_bytes()

            _check_legal_files(package, read_file, archive=path.name)
            # Apache archives also carry the legal inputs used by the nested build.
            project_dir = package.relative_to(ROOT) if path == source else Path(".")
            if project_dir != Path("."):
                _check_legal_files(package, read_file, archive=path.name, prefix=project_dir)
            if name == "apache-hamilton-lsp":
                read_file(project_dir / "tests/ls_setup.py")
            if (package / "LICENSE-wheel").is_file():
                member = project_dir / "LICENSE-wheel"
                if read_file(member) != (package / "LICENSE-wheel").read_bytes():
                    raise ValueError(f"{path.name}: incorrect {member}")
                config = project_dir / "pyproject.toml"
                project = tomllib.loads(read_file(config).decode())["project"]
                if set(project.get("license-files", [])) != {
                    "LICENSE-wheel",
                    "NOTICE",
                    "DISCLAIMER",
                }:
                    raise ValueError(f"{path.name}: incorrect wheel license-files in {config}")
            report = directory / f"rat-report-{path.name.removesuffix('.tar.gz')}.xml"
            if not _scan_source(tree, jar, report, report_only):
                valid = False
    return valid


# ============================================================================
# List Contents
# ============================================================================


def _list_tar_gz_contents(artifact_path: str) -> None:
    """List contents of a tar.gz archive."""
    print(f"\nContents of: {os.path.basename(artifact_path)}")
    print("=" * 80)

    try:
        with tarfile.open(artifact_path, "r:gz") as tar:
            members = tar.getmembers()

            print(f"Total files: {len(members)}\n")

            # Group by type
            files = [m for m in members if m.isfile()]
            dirs = [m for m in members if m.isdir()]
            symlinks = [m for m in members if m.issym() or m.islnk()]

            print(f"Files: {len(files)}, Directories: {len(dirs)}, Symlinks: {len(symlinks)}\n")

            # Show all files
            print("Files:\n")

            for member in members:
                size = f"{member.size:>12,}" if member.isfile() else "        <dir>"
                prefix = "  "
                if member.issym() or member.islnk():
                    prefix = "→ "
                    if member.linkname:
                        print(f"{prefix}{member.name} -> {member.linkname}")
                        continue
                print(f"{prefix}{member.name:<70} {size}")

    except Exception as e:
        print(f"Error reading archive: {e}")


def _list_wheel_contents(wheel_path: str) -> None:
    """List contents of a wheel file."""
    print(f"\nContents of: {os.path.basename(wheel_path)}")
    print("=" * 80)

    try:
        with zipfile.ZipFile(wheel_path, "r") as whl:
            file_list = whl.namelist()

            print(f"Total files: {len(file_list)}\n")

            # Group by directory
            top_level_dirs = {}
            for file in file_list:
                top_dir = file.split("/")[0]
                top_level_dirs[top_dir] = top_level_dirs.get(top_dir, 0) + 1

            print("Top-level structure:")
            for dir_name, count in sorted(top_level_dirs.items()):
                print(f"  {dir_name:<50} ({count} files)")

            # Show all files
            print("\nFiles:\n")

            for filename in sorted(file_list):
                info = whl.getinfo(filename)
                size = f"{info.file_size:>12,}" if not filename.endswith("/") else "        <dir>"
                print(f"  {filename:<70} {size}")

    except Exception as e:
        print(f"Error reading wheel: {e}")


def list_contents(artifact_path: str) -> None:
    """List contents of a specific artifact."""
    _print_section("Listing Artifact Contents")

    if not os.path.exists(artifact_path):
        _fail(f"Artifact not found: {artifact_path}")

    if artifact_path.endswith(".tar.gz"):
        _list_tar_gz_contents(artifact_path)
    elif artifact_path.endswith(".whl"):
        _list_wheel_contents(artifact_path)
    else:
        _fail(f"Unsupported file type: {artifact_path}\nSupported: .tar.gz, .whl")


# ============================================================================
# Command Handlers
# ============================================================================


def cmd_signatures(args) -> bool:
    """Verify signatures and checksums."""
    return verify_signatures(args.artifacts_dir)


def cmd_licenses(args) -> bool:
    """Verify licenses with Apache RAT."""
    if not args.rat_jar:
        _fail("--rat-jar is required for license verification")

    return verify_licenses(args.artifacts_dir, args.rat_jar, args.report_only)


def cmd_all(args) -> bool:
    """Verify everything: signatures, checksums, and licenses."""
    _print_section("Complete Apache Artifacts Verification")

    # Step 1: Verify signatures
    print("\n[1/2] Verifying signatures and checksums...")
    signatures_ok = verify_signatures(args.artifacts_dir)

    # Step 2: Verify licenses
    print("\n[2/2] Verifying licenses with Apache RAT...")
    licenses_ok = verify_licenses(args.artifacts_dir, args.rat_jar, args.report_only)
    return signatures_ok and licenses_ok


def cmd_list_contents(args) -> None:
    """List contents of a specific artifact."""
    list_contents(args.artifact)


def cmd_twine_check(args) -> bool:
    """Verify wheel metadata with twine."""
    _print_section("Verifying Wheel Metadata with Twine")

    wheel_pattern = f"{args.artifacts_dir}/apache_hamilton*.whl"
    wheel_files = glob.glob(wheel_pattern)

    if not wheel_files:
        print(f"❌ No wheel found matching: {wheel_pattern}")
        return False

    for wheel_path in wheel_files:
        print(f"\nChecking {os.path.basename(wheel_path)}...")
        try:
            subprocess.run(
                ["twine", "check", wheel_path],
                check=True,
                capture_output=True,
                text=True,
            )
            print(f"  ✓ {os.path.basename(wheel_path)} metadata is valid")
        except subprocess.CalledProcessError as e:
            print(f"  ✗ Twine check failed: {e.stderr}")
            return False

    print("\n✅ All wheels passed twine validation")
    return True


# ============================================================================
# CLI Entry Point
# ============================================================================


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Apache Artifacts Verification Tool",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # List contents of a specific artifact
  uv run --no-project python scripts/verify_apache_artifacts.py list-contents dist/apache-hamilton-0.41.0-incubating-src.tar.gz
  uv run --no-project python scripts/verify_apache_artifacts.py list-contents dist/apache_hamilton-0.41.0-py3-none-any.whl

  # Verify signatures and checksums only
  uv run --no-project python scripts/verify_apache_artifacts.py signatures

  # Verify licenses with Apache RAT
  uv run --no-project python scripts/verify_apache_artifacts.py licenses --rat-jar /path/to/apache-rat.jar

  # Verify everything
  uv run --no-project python scripts/verify_apache_artifacts.py all --rat-jar /path/to/apache-rat.jar

  # Report-only mode (don't fail on license issues)
  uv run --no-project python scripts/verify_apache_artifacts.py licenses --rat-jar /path/to/apache-rat.jar --report-only

  # Custom artifacts directory
  uv run --no-project python scripts/verify_apache_artifacts.py all --artifacts-dir /path/to/artifacts --rat-jar /path/to/rat.jar
        """,
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # list-contents subcommand
    list_parser = subparsers.add_parser(
        "list-contents", help="List contents of a specific artifact"
    )
    list_parser.add_argument("artifact", help="Path to artifact file (.tar.gz or .whl)")

    # signatures subcommand
    sig_parser = subparsers.add_parser(
        "signatures", help="Verify GPG signatures and SHA512 checksums"
    )
    sig_parser.add_argument(
        "--artifacts-dir",
        default="dist",
        help="Directory containing artifacts (default: dist)",
    )

    # licenses subcommand
    lic_parser = subparsers.add_parser("licenses", help="Verify licenses with Apache RAT")
    lic_parser.add_argument(
        "--artifacts-dir",
        default="dist",
        help="Directory containing artifacts (default: dist)",
    )
    lic_parser.add_argument("--rat-jar", required=True, help="Path to Apache RAT JAR file")
    lic_parser.add_argument(
        "--report-only",
        action="store_true",
        help="Generate report but don't fail on issues",
    )

    # all subcommand
    all_parser = subparsers.add_parser("all", help="Verify everything (signatures + licenses)")
    all_parser.add_argument(
        "--artifacts-dir",
        default="dist",
        help="Directory containing artifacts (default: dist)",
    )
    all_parser.add_argument("--rat-jar", required=True, help="Path to Apache RAT 0.18 JAR file")
    all_parser.add_argument(
        "--report-only",
        action="store_true",
        help="Generate report but don't fail on license issues",
    )

    # twine-check subcommand
    twine_parser = subparsers.add_parser("twine-check", help="Verify wheel metadata with twine")
    twine_parser.add_argument(
        "--artifacts-dir",
        default="dist",
        help="Directory containing artifacts (default: dist)",
    )

    args = parser.parse_args()

    # Dispatch to command handler
    success = False
    try:
        if args.command == "list-contents":
            cmd_list_contents(args)
            sys.exit(0)
        elif args.command == "signatures":
            success = cmd_signatures(args)
        elif args.command == "licenses":
            success = cmd_licenses(args)
        elif args.command == "all":
            success = cmd_all(args)
        elif args.command == "twine-check":
            success = cmd_twine_check(args)
        else:
            _fail(f"Unknown command: {args.command}")
    except KeyboardInterrupt:
        print("\n\n⚠️  Interrupted by user")
        sys.exit(130)
    except Exception as e:
        print(f"\n❌ Unexpected error: {e}")
        import traceback

        traceback.print_exc()
        sys.exit(1)

    if success:
        print("\n✅ Verification completed successfully!")
        sys.exit(0)
    else:
        print("\n❌ Verification failed.")
        sys.exit(1)


if __name__ == "__main__":
    main()
