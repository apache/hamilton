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
SVN_DEV = "https://dist.apache.org/repos/dist/dev/incubator"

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
    if args.sign:
        required_tools.append("gpg")
    if args.upload:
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
            "For an unsigned local build, omit --sign and --upload.\n"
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


def _stage_ui_assets(root: Path, package: Path, frontend: Path) -> None:
    # A local rebuild can start with assets from an earlier UI build.
    # Replace them only in the disposable copy, never in the caller's tree.
    target = package / "hamilton_ui/build"
    if not target.parent.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"UI destination escapes the staging directory: {target}")
    if target.is_symlink():
        target.unlink()
    elif target.exists():
        shutil.rmtree(target)
    shutil.copytree(frontend / "build", target)


def _build_distributions(root: Path, config: dict, version: str) -> list[Path]:
    """Build only inside a disposable source tree, including for voter rebuilds."""
    package = root / config["working_dir"]
    name = config["name"].replace("-", "_")
    dist = package / "dist"
    sdist = dist / f"{name}-{version}.tar.gz"
    wheel = dist / f"{name}-{version}-py3-none-any.whl"
    env = os.environ.copy()
    # Both builds use the commit timestamp stored by git archive. Do not let
    # an unrelated SOURCE_DATE_EPOCH from the calling shell change the files.
    env["SOURCE_DATE_EPOCH"] = str(int((package / "pyproject.toml").stat().st_mtime))
    flit = ["flit", "build", "--no-use-vcs"]
    wheel_license = package / "LICENSE-wheel"
    is_ui = config["name"] == "apache-hamilton-ui"

    if is_ui or wheel_license.exists():
        subprocess.run([*flit, "--format", "sdist"], cwd=package, env=env, check=True)
        if is_ui:
            frontend = root / "ui/frontend"
            for command in (["npm", "ci"], ["npm", "run", "build"], ["npm", "run", "licenses"]):
                subprocess.run(command, cwd=frontend, env=env, check=True)
            _stage_ui_assets(root, package, frontend)
        if wheel_license.exists():
            # The sdist selects LICENSE-wheel for ordinary Flit builds. Stage the
            # same text as LICENSE in the disposable release wheel build only.
            project = package / "pyproject.toml"
            config_text = project.read_text()
            wheel_config = config_text.replace(
                'license-files = ["LICENSE-wheel", "NOTICE", "DISCLAIMER"]',
                'license-files = ["LICENSE", "NOTICE", "DISCLAIMER"]',
            )
            if wheel_config == config_text:
                raise ValueError(f"Could not stage the wheel license in {project}")
            project.write_text(wheel_config)
            shutil.copyfile(wheel_license, package / "LICENSE")
        flit.extend(["--format", "wheel"])

    subprocess.run(flit, cwd=package, env=env, check=True)
    for path in (sdist, wheel):
        if not path.is_file():
            raise FileNotFoundError(f"Missing build output: {path}")
    if is_ui:
        subprocess.run(
            [sys.executable, "check_licenses.py", "--wheel", wheel.resolve()],
            cwd=frontend,
            check=True,
        )
    subprocess.run(["twine", "check", sdist, wheel], check=True)
    return [sdist, wheel]


def create_release_artifacts(
    package_config: dict, version: str, sign: bool = False, rebuild: bool = False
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

        if sign and not rebuild:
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
    svn_path = f"{SVN_DEV}/{PROJECT_SHORT_NAME}/{package_name}/{version}-RC{rc_num}"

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


def main(argv=None):
    """Build locally unless the release manager explicitly requests more steps."""
    parser = argparse.ArgumentParser(
        description="Build unsigned Hamilton artifacts locally by default. Git tags are never pushed.",
        allow_abbrev=False,
    )
    parser.add_argument("--package", required=True, choices=PACKAGE_CONFIGS)
    parser.add_argument("version", help="Package version, e.g. 1.90.0")
    parser.add_argument("rc_num", help="Candidate number, e.g. 0 for RC0")
    parser.add_argument("apache_id", nargs="?", help="Apache user ID for --upload")
    parser.add_argument(
        "--sign", action="store_true", help="Sign locally and write SHA512 checksums"
    )
    parser.add_argument(
        "--tag", action="store_true", help="Create the local RC tag after a successful build"
    )
    parser.add_argument(
        "--upload",
        action="store_true",
        help="Stage the signed files on Apache SVN. Requires --sign, an Apache ID and a matching local RC tag or --tag.",
    )
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="Rebuild only the Python packages from extracted ASF source",
    )
    args = parser.parse_args(argv)
    if args.rebuild and (args.sign or args.tag or args.upload):
        parser.error("--rebuild cannot be combined with --sign, --tag or --upload")
    if args.upload and not (args.sign and args.apache_id):
        parser.error("--upload requires --sign and an Apache user ID")
    if not args.rc_num.isdecimal():
        parser.error("RC number must be a non-negative integer")

    config = PACKAGE_CONFIGS[args.package]
    name = config["name"]
    check_prerequisites(args)
    current = get_version_from_file(config)
    if current != args.version:
        sys.exit(f"Expected version {current} from {config['version_file']}, got {args.version}")

    if (args.sign or args.tag) and subprocess.check_output(["git", "status", "--porcelain"]):
        sys.exit("Commit or stash changes before signing or tagging a release from HEAD.")

    tag = f"{name}-v{args.version}-incubating-RC{args.rc_num}"
    if args.tag or args.upload:
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        exists = bool(subprocess.check_output(["git", "tag", "--list", tag]))
        if exists:
            target = subprocess.check_output(
                ["git", "rev-parse", f"refs/tags/{tag}^{{commit}}"], text=True
            ).strip()
            if target != head:
                sys.exit(f"{tag} does not point to HEAD. Choose a new RC number.")
        elif not args.tag:
            sys.exit(f"Missing local tag {tag}. Use --tag to create it.")

    artifacts = create_release_artifacts(config, args.version, sign=args.sign, rebuild=args.rebuild)
    if not artifacts:
        sys.exit("No artifacts produced.")
    print("Built locally:", *artifacts, sep="\n  ")
    if args.tag or args.upload:
        if subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() != head:
            sys.exit("HEAD changed during the build. Run the build again.")
        if not exists and args.tag:
            subprocess.run(["git", "tag", tag, head], check=True)
            print(f"Created local tag {tag}")

    if args.upload:
        url = svn_upload(name, args.version, args.rc_num, artifacts, args.apache_id)
        if not url:
            sys.exit("SVN upload failed.")
        generate_email_template(name, args.version, args.rc_num, url)
        print(f"Push the RC tag manually before calling the vote: git push origin refs/tags/{tag}")


if __name__ == "__main__":
    main()
