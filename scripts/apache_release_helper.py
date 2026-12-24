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
#   "flit",
#   "twine",
# ]
# ///

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from pathlib import Path

# --- Configuration ---
PROJECT_SHORT_NAME = "hamilton"

# Package configurations: each Hamilton package has its own settings
PACKAGE_CONFIGS = {
    "hamilton": {
        "source_paths": ["hamilton", "pyproject.toml", "README.md"],
        "name": "apache-hamilton",
        "working_dir": ".",
        "version_file": "hamilton/version.py",
        "version_pattern": r"VERSION = \((\d+), (\d+), (\d+)(, \"(\w+)\")?\)",
        "version_extractor": lambda match: f"{match.group(1)}.{match.group(2)}.{match.group(3)}",
    },
    "sdk": {
        "source_paths": ["ui/sdk", "examples/hamilton_ui"],
        "name": "apache-hamilton-sdk",
        "working_dir": "ui/sdk",
        "version_file": "ui/sdk/pyproject.toml",
        "version_pattern": r'version\s*=\s*"(\d+\.\d+\.\d+)"',
        "version_extractor": lambda match: match.group(1),
    },
    "lsp": {
        "source_paths": ["dev_tools/language_server"],
        "name": "apache-hamilton-lsp",
        "working_dir": "dev_tools/language_server",
        "version_file": "dev_tools/language_server/pyproject.toml",
        "version_pattern": r'version\s*=\s*"(\d+\.\d+\.\d+)"',
        "version_extractor": lambda match: match.group(1),
    },
    "contrib": {
        "source_paths": ["contrib", "examples/contrib", ":(exclude)contrib/docs"],
        "name": "apache-hamilton-contrib",
        "working_dir": "contrib",
        "version_file": "contrib/pyproject.toml",
        "version_pattern": r'version\s*=\s*"(\d+\.\d+\.\d+)"',
        "version_extractor": lambda match: match.group(1),
    },
    "ui": {
        "source_paths": ["ui/backend", "ui/frontend", "ui/admin.py"],
        "name": "apache-hamilton-ui",
        "working_dir": "ui/backend",
        "version_file": "ui/backend/pyproject.toml",
        "version_pattern": r'version\s*=\s*"(\d+\.\d+\.\d+)"',
        "version_extractor": lambda match: match.group(1),
    },
}

# Legacy configuration (kept for backward compatibility with single VERSION_FILE references)
VERSION_FILE = "hamilton/version.py"
VERSION_PATTERN = r"VERSION = \((\d+), (\d+), (\d+)(, \"(\w+)\")?\)"


def get_version_from_file(package_config: dict) -> str:
    """Get the version from a file using package-specific configuration."""
    import re

    file_path = package_config["version_file"]
    pattern = package_config["version_pattern"]
    extractor = package_config["version_extractor"]

    with open(file_path) as f:
        content = f.read()
    match = re.search(pattern, content)
    if match:
        # Check for RC in the match (only for main hamilton package)
        if len(match.groups()) >= 5 and match.group(5):
            raise ValueError("Do not commit RC to the version file.")
        version = extractor(match)
        return version
    raise ValueError(f"Could not find version in {file_path}")


def check_prerequisites(args):
    required_tools = ["flit", "twine"]
    if not args.rebuild:
        required_tools.append("git")
    if not args.no_sign:
        required_tools.append("gpg")
    if not args.no_upload:
        required_tools.append("svn")
    if args.package == "ui":
        required_tools.extend(["node", "npm"])
    for tool in required_tools:
        if shutil.which(tool) is None:
            sys.exit(f"Required command not found on PATH: {tool}")


def sign_artifacts(archive_name: str) -> list[str] | None:
    """Creates signed files for the designated artifact."""
    files = []
    # Sign the tarball with GPG. The user must have a key configured.
    try:
        subprocess.run(
            ["gpg", "--armor", "--output", f"{archive_name}.asc", "--detach-sig", archive_name],
            check=True,
        )
        files.append(f"{archive_name}.asc")
        print(f"Created GPG signature: {archive_name}.asc")
    except subprocess.CalledProcessError as e:
        print(f"Error signing tarball: {e}")
        print(
            "Tip: if you don't have a GPG key configured, re-run with --no-sign (and optionally\n"
            "--no-upload) to skip signing and SVN upload (useful for local testing).\n"
            "To set up a GPG key for real releases:\n"
            "  1. gpg --gen-key\n"
            "  2. gpg --list-secret-keys   # note your KEYID\n"
            "  3. gpg --armor --export <KEYID> >> KEYS\n"
            "  4. Set default-key <KEYID> in ~/.gnupg/gpg.conf if you have multiple keys.\n"
            "  5. Upload your key fingerprint to id.apache.org before voting."
        )
        return None

    # Generate SHA512 checksum.
    sha512_hash = hashlib.sha512()
    with open(archive_name, "rb") as f:
        while True:
            data = f.read(65536)
            if not data:
                break
            sha512_hash.update(data)

    with open(f"{archive_name}.sha512", "w") as f:
        f.write(f"{sha512_hash.hexdigest()}\n")
    print(f"Created SHA512 checksum: {archive_name}.sha512")
    files.append(f"{archive_name}.sha512")
    return files


def _archive_source(config: dict, version: str, staging: Path) -> Path:
    """Export the committed package, tests and build inputs under one ASF source prefix."""
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    prefix = f"{config['name']}-{version}-incubating-src"
    archive = staging / f"{prefix}.tar.gz"
    package = Path(config["working_dir"])
    paths = [*config["source_paths"], "scripts", ".rat-excludes"]
    if package == Path("."):
        # Keep the core examples and tests in sync with the Flit configuration.
        project = tomllib.loads(
            subprocess.check_output(["git", "show", f"{commit}:pyproject.toml"], text=True)
        )
        for pattern in project["tool"]["flit"]["sdist"]["include"]:
            if pattern.endswith("/**") and pattern != "scripts/**":
                paths.append(pattern.removesuffix("/**"))

    # Each archive needs top-level legal files even for nested packages. Read these
    # from the same Git object as the source, with the license for the shipped files.
    extra = []
    for name in ("LICENSE", "NOTICE", "DISCLAIMER"):
        source = package / name
        if (
            name == "LICENSE"
            and package == Path(".")
            and subprocess.check_output(["git", "ls-tree", "--name-only", commit, "LICENSE-python"])
        ):
            source = Path("LICENSE-python")
        target = staging / name
        target.write_bytes(
            subprocess.check_output(["git", "show", f"{commit}:{source.as_posix()}"])
        )
        extra.append(f"--add-file={target}")

    subprocess.run(
        [
            "git",
            "archive",
            "--format=tar.gz",
            f"--prefix={prefix}/",
            f"--output={archive}",
            *extra,
            commit,
            *paths,
        ],
        check=True,
    )
    return archive


def _build_distributions(root: Path, config: dict, version: str) -> list[Path]:
    """Build only inside a disposable source tree, including for voter rebuilds."""
    package = root / config["working_dir"]
    name = config["name"].replace("-", "_")
    dist = package / "dist"
    sdist = dist / f"{name}-{version}.tar.gz"
    wheel = dist / f"{name}-{version}-py3-none-any.whl"
    env = os.environ.copy()
    env.setdefault("SOURCE_DATE_EPOCH", str(int((package / "pyproject.toml").stat().st_mtime)))
    flit = ["flit", "build", "--no-use-vcs"]
    wheel_license = package / "LICENSE-wheel"
    is_ui = config["name"] == "apache-hamilton-ui"

    if is_ui or wheel_license.exists():
        subprocess.run([*flit, "--format", "sdist"], cwd=package, env=env, check=True)
        if is_ui:
            frontend = root / "ui/frontend"
            for command in (["npm", "ci"], ["npm", "run", "build"], ["npm", "run", "licenses"]):
                subprocess.run(command, cwd=frontend, env=env, check=True)
            shutil.copytree(frontend / "build", package / "hamilton_ui/build")
        if wheel_license.exists():
            shutil.copyfile(wheel_license, package / "LICENSE")
        flit.extend(["--format", "wheel"])

    subprocess.run(flit, cwd=package, env=env, check=True)
    for path in (sdist, wheel):
        if not path.is_file():
            raise FileNotFoundError(f"Missing build output: {path}")
    subprocess.run(["twine", "check", sdist, wheel], check=True)
    return [sdist, wheel]


def create_release_artifacts(
    package_config: dict, version: str, no_sign: bool = False, rebuild: bool = False
) -> list[str]:
    """Produce the voted source and the two Python distributions retained alongside it."""
    output = Path(package_config["working_dir"]).resolve() / "dist"
    with tempfile.TemporaryDirectory() as tmp:
        staging = Path(tmp)
        artifacts = []
        if rebuild:
            # An extracted source release has no Git metadata. Keep it pristine.
            root = staging / "source"
            shutil.copytree(
                Path.cwd(),
                root,
                symlinks=True,
                ignore=shutil.ignore_patterns(
                    ".git", ".venv", "dist", "__pycache__", "node_modules"
                ),
            )
        else:
            source = _archive_source(package_config, version, staging)
            artifacts.append(source)
            with tarfile.open(source) as archive:
                archive.extractall(staging, filter="data")
            root = staging / source.name.removesuffix(".tar.gz")
        artifacts.extend(_build_distributions(root, package_config, version))

        if not (no_sign or rebuild):
            for path in artifacts.copy():
                sidecars = sign_artifacts(str(path))
                if sidecars is None:
                    raise ValueError(f"Could not sign {path.name}")
                artifacts.extend(map(Path, sidecars))

        # Wait until the build and any signing have succeeded. A rerun may change
        # versions or switch from signed to unsigned, leaving misleading sidecars.
        if output.is_symlink():
            raise ValueError(f"Refusing to clean a symlinked output directory: {output}")
        output.mkdir(exist_ok=True)
        name = package_config["name"]
        for prefix in (name, name.replace("-", "_")):
            for previous in output.glob(f"{prefix}-[0-9]*"):
                artifact = previous.name.removesuffix(".asc").removesuffix(".sha512")
                if artifact.endswith((".tar.gz", ".whl")) and (
                    previous.is_file() or previous.is_symlink()
                ):
                    previous.unlink()
        for path in artifacts:
            shutil.copyfile(path, output / path.name)
        return [str(output / path.name) for path in artifacts]


def svn_upload(package_name: str, version, rc_num, files_to_import: list[str], apache_id):
    """Uploads the artifacts to the ASF dev distribution repository.

    files_to_import: Get the files to import (tarball, asc, sha512).
    """
    print("Uploading artifacts to ASF SVN...")
    # Include package name in SVN path for multi-package support
    svn_path = f"https://dist.apache.org/repos/dist/dev/incubator/{PROJECT_SHORT_NAME}/{package_name}/{version}-RC{rc_num}"

    try:
        # Create a new directory for the release candidate.
        # Tolerate an already-existing directory (e.g. re-running after a
        # partial upload): mkdir failing because the path exists is not fatal,
        # we still want to import the files below.
        print(
            f"Creating directory for {package_name} {version}-incubating-RC{rc_num}... at {svn_path}"
        )
        mkdir_result = subprocess.run(
            [
                "svn",
                "mkdir",
                "--parents",
                "-m",
                f"Creating directory for {package_name} {version}-incubating-RC{rc_num}",
                svn_path,
            ],
            capture_output=True,
            text=True,
        )
        if mkdir_result.returncode != 0:
            if "already exists" in (mkdir_result.stderr or ""):
                print(f"Directory already exists at {svn_path}, continuing to import files.")
            else:
                print(f"Error creating SVN directory: {mkdir_result.stderr.strip()}")
                return None

        # Use svn import for the new directory.
        for file_path in files_to_import:
            subprocess.run(
                [
                    "svn",
                    "import",
                    file_path,
                    f"{svn_path}/{os.path.basename(file_path)}",
                    "-m",
                    f"Adding {os.path.basename(file_path)}",
                    "--username",
                    apache_id,
                ],
                check=True,
            )
            print(f"Imported {file_path} to {svn_path}")

        print(f"Artifacts successfully uploaded to: {svn_path}")
        return svn_path

    except subprocess.CalledProcessError as e:
        print(f"Error during SVN upload: {e}")
        print("Make sure you have svn access configured for your Apache ID.")
        return None


def generate_email_template(package_name: str, version, rc_num, svn_url):
    """Generates the content for the [VOTE] email."""
    print("Generating email template...")
    version_with_incubating = f"{version}-incubating"
    tag = f"{package_name}-v{version_with_incubating}-RC{rc_num}"

    email_content = f"""[VOTE] Release Apache {PROJECT_SHORT_NAME} - {package_name} {version_with_incubating} (release candidate {rc_num})

Hi all,

This is a call for a vote on releasing Apache {PROJECT_SHORT_NAME} {package_name} {version_with_incubating},
release candidate {rc_num}.

This release includes the following changes (see CHANGELOG for details):
- [List key changes here]

The artifacts for this release candidate can be found at:
{svn_url}

The Git tag to be voted upon is:
{tag}

The release hash is:
[Insert git commit hash here]


Release artifacts are signed with the following key:
[Insert your GPG key ID here]
The KEYS file is available at:
https://downloads.apache.org/incubator/{PROJECT_SHORT_NAME}/KEYS

Please download, verify, and test the release candidate.

For testing, please run some of the examples, scripts/qualify.sh has
a sampling of them to run.

The vote will run for a minimum of 72 hours.
Please vote:

[ ] +1 Release this package as Apache {PROJECT_SHORT_NAME} {package_name} {version_with_incubating}
[ ] +0 No opinion
[ ] -1 Do not release this package because... (Please provide a reason)

Checklist for reference:
[ ] Official source archive has incubating in its name.
[ ] Download links are valid.
[ ] Checksums and signatures.
[ ] LICENSE/NOTICE/DISCLAIMER files exist
[ ] No unexpected binary files
[ ] All source files have ASF headers
[ ] Can compile from source

On behalf of the Apache {PROJECT_SHORT_NAME} PPMC,
[Your Name]
"""
    print("\n" + "=" * 80)
    print("EMAIL TEMPLATE (COPY AND PASTE TO YOUR MAILING LIST)")
    print("=" * 80)
    print(email_content)
    print("=" * 80)


def main():
    """
    ### How to Use the Updated Script

    1.  **Install the `flit` module**:
        ```bash
        pip install flit
        ```
    2.  **Configure the Script**: The script now supports multiple Hamilton packages.
        Available packages: hamilton, sdk, lsp, contrib, ui
    3.  **Prerequisites**:
        * You must have `git`, `gpg`, `svn`, and the `flit` Python module installed.
        * Your GPG key and SVN access must be configured for your Apache ID.
    4.  **Run the Script**:
        Open your terminal, navigate to the root of your project directory, and run the script
        with the desired package, version, release candidate number, and Apache ID.

    Note: if you have multiple gpg keys, specify the default in ~/.gnupg/gpg.conf add a line with `default-key <KEYID>`.

    Use --no-sign (-ns) to skip GPG signing (e.g., when a key is not available locally).
    This implicitly sets --no-upload, since unsigned artifacts must never be published.
    Use --no-upload (-nu) alone to build and sign without publishing (e.g., to rehearse signing).

    Examples:
        python apache_release_helper.py --package hamilton 1.89.0 0 your_apache_id
        python apache_release_helper.py --package sdk 0.8.0 0 your_apache_id
        python apache_release_helper.py --package lsp 0.1.0 0 your_apache_id
        python apache_release_helper.py --package contrib 0.0.8 0 your_apache_id
        python apache_release_helper.py --package ui 0.0.17 0 your_apache_id
        python apache_release_helper.py -ns --package ui 0.0.18 0
    """
    parser = argparse.ArgumentParser(
        description="Automates parts of the Apache release process for Hamilton packages."
    )
    parser.add_argument(
        "--package",
        required=True,
        choices=list(PACKAGE_CONFIGS.keys()),
        help="Which Hamilton package to release (hamilton, sdk, lsp, contrib, ui)",
    )
    parser.add_argument("version", help="The new release version (e.g., '1.0.0').")
    parser.add_argument("rc_num", help="The release candidate number (e.g., '0' for RC0).")
    parser.add_argument(
        "apache_id",
        nargs="?",
        default=None,
        help="Your Apache user ID. Required unless --no-upload is set.",
    )
    parser.add_argument(
        "-ns",
        "--no-sign",
        action="store_true",
        help="Skip GPG signing. Unsigned artifacts cannot be used for an official release vote.",
    )
    parser.add_argument(
        "-nu",
        "--no-upload",
        action="store_true",
        help="Skip git tagging and SVN upload. Useful for validating the build locally.",
    )
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="Rebuild the sdist and wheel from extracted ASF source without signing, tagging or uploading.",
    )
    args = parser.parse_args()
    if args.rebuild:
        args.no_sign = True

    if args.no_sign:
        args.no_upload = True  # never upload unsigned artifacts

    package_key = args.package
    version = args.version
    rc_num = args.rc_num
    apache_id = args.apache_id

    if not args.no_upload and not apache_id:
        parser.error("apache_id is required unless --no-upload (or --no-sign) is set.")

    # Get package configuration
    package_config = PACKAGE_CONFIGS[package_key]
    package_name = package_config["name"]

    print(f"\n{'=' * 80}")
    print(f"  Apache Hamilton Release Helper - {package_name}")
    print(f"{'=' * 80}\n")

    check_prerequisites(args)

    # Validate version matches what's in the version file
    current_version = get_version_from_file(package_config)
    print(f"Current version in {package_config['version_file']}: {current_version}")
    if current_version != version:
        print("Update the version in the version file to match the expected version.")
        sys.exit(1)

    if not args.no_sign and subprocess.check_output(["git", "status", "--porcelain"]):
        sys.exit("Commit or stash changes before signing a release from HEAD.")

    # Create git tag (from repo root)
    tag_name = f"{package_name}-v{version}-incubating-RC{rc_num}"
    if args.no_upload:
        print(f"\n[--no-upload] Skipping git tag creation: {tag_name}")
    else:
        print(f"\nChecking for git tag '{tag_name}'...")
        try:
            # Check if the tag already exists
            existing_tag = subprocess.check_output(["git", "tag", "-l", tag_name]).decode().strip()
            if existing_tag == tag_name:
                if subprocess.check_output(
                    ["git", "rev-parse", f"{tag_name}^{{commit}}"]
                ) != subprocess.check_output(["git", "rev-parse", "HEAD"]):
                    sys.exit(f"{tag_name} does not point to HEAD. Choose a new RC number.")
                print(f"Git tag '{tag_name}' already exists.")
                response = input(
                    "Do you want to continue without creating a new tag? (y/n): "
                ).lower()
                if response != "y":
                    print("Aborting.")
                    sys.exit(1)
            else:
                # Tag does not exist, create it
                print(f"Creating git tag '{tag_name}'...")
                subprocess.run(["git", "tag", tag_name], check=True)
                print(f"Git tag {tag_name} created.")
        except subprocess.CalledProcessError as e:
            print(f"Error checking or creating Git tag: {e}")
            sys.exit(1)

    # Create artifacts
    print(f"\n{'=' * 80}")
    print("  Building Release Artifacts")
    print(f"{'=' * 80}\n")
    files_to_upload = create_release_artifacts(
        package_config, version, no_sign=args.no_sign, rebuild=args.rebuild
    )
    if not files_to_upload:
        sys.exit(1)

    if args.no_upload:
        print(f"\n{'=' * 80}")
        print("  [--no-upload] Skipping SVN upload")
        print(f"{'=' * 80}\n")
        print("Artifacts built successfully:")
        for f in files_to_upload:
            print(f"  {f}")
        if args.no_sign:
            print("\nNote: artifacts are unsigned and cannot be used for an official release vote.")
    else:
        # Upload artifacts
        print(f"\n{'=' * 80}")
        print("  Uploading to Apache SVN")
        print(f"{'=' * 80}\n")
        # NOTE: You MUST have your SVN client configured to use your Apache ID and have permissions.
        svn_url = svn_upload(package_name, version, rc_num, files_to_upload, apache_id)
        if not svn_url:
            sys.exit(1)

        # Generate email
        print(f"\n{'=' * 80}")
        print("  Vote Email Template")
        print(f"{'=' * 80}\n")
        generate_email_template(package_name, version, rc_num, svn_url)

        print("\n" + "=" * 80)
        print("  Process Complete!")
        print("=" * 80)
        print("\nNext steps:")
        print(f"1. Push the git tag: git push origin {tag_name}")
        print("2. Copy the email template above and send to dev@hamilton.apache.org")
        print("3. Wait for votes (minimum 72 hours)")
        print("\n")


if __name__ == "__main__":
    main()
