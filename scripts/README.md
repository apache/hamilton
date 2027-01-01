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

# What goes to SVN and PyPI

Vote on the **official Apache source archive**, the file ending in
`-incubating-src.tar.gz`. The other tarball is the Python source distribution
(sdist). For example, a core release produces these three files.

| Artifact | Filename | Destination |
| --- | --- | --- |
| Official Apache source for voting and rebuilding | `apache-hamilton-1.90.0-incubating-src.tar.gz` | Apache SVN |
| Python source distribution (sdist) | `apache_hamilton-1.90.0.tar.gz` | Apache SVN and PyPI |
| Python wheel | `apache_hamilton-1.90.0-py3-none-any.whl` | Apache SVN and PyPI |

The PPMC and mentors agreed to retain both Python convenience distributions
on SVN so reviewers can compare them with the exact files published on PyPI.
Keep their filenames and bytes unchanged. [PEP 625](https://peps.python.org/pep-0625/)
defines the sdist filename and [PEP 427](https://peps.python.org/pep-0427/)
defines the wheel filename. Neither format allows an extra `-incubating`
suffix, and [PEP 440](https://peps.python.org/pep-0440/) does not allow
`incubating` in the release version. Only the official Apache archive carries
that label.

The LSP sdist includes a pygls-derived test, so its `LICENSE` credits pygls.
The wheel omits that test. Flit uses `project.license-files` to package
`LICENSE-wheel` in both the release wheel and a wheel built from the sdist.
Keep both license files in the sdist.

# Packages

Apache Hamilton consists of 5 independently versioned packages:

| Package | Key | Working Directory | Description |
|---|---|---|---|
| `apache-hamilton` | `hamilton` | `.` | Core library (must be released first) |
| `apache-hamilton-sdk` | `sdk` | `ui/sdk` | Tracking SDK |
| `apache-hamilton-contrib` | `contrib` | `contrib` | Community dataflows |
| `apache-hamilton-ui` | `ui` | `ui/backend` | Web UI server |
| `apache-hamilton-lsp` | `lsp` | `dev_tools/language_server` | Language server |

The core `apache-hamilton` package must be released first. The other four packages depend on it but not on each other.

# Scripts Reference

| Script | Purpose |
|---|---|
| `scripts/apache_release_helper.py` | Build artifacts, sign, tag, upload RC to SVN, generate vote email |
| `scripts/promote_rc.sh` | Copy the voted SVN revision from dev to release |
| `scripts/tag_release.sh` | Create the final (non-RC) `-incubating` release tag on the merge commit |
| `scripts/verify_apache_artifacts.py` | Verify GPG signatures, checksums, and license headers |
| `scripts/verification-script.sh` | End-to-end RC validation (download, verify, build, test, examples) |
| `scripts/generate_announce_email.py` | Generate vote result, announcement email, and Slack message |
| `scripts/qualify.sh` | Run a sampling of examples for quick qualification |
| `scripts/setup_keys.sh` | Set up GPG keys for signing |
| `sf-hamilton*-redirect/build.sh` | Build the `sf-hamilton*` redirect package for its `apache-hamilton*` package at a given version |

# Release Process

## Environment Setup

We recommend using [uv](https://docs.astral.sh/uv/) for Python environment management. It handles Python versions, virtual environments, and dependency installation in a single tool.

### Prerequisites

- Python 3.11+
- `uv` ([install guide](https://docs.astral.sh/uv/getting-started/installation/))
- The build and upload tools in the `release` dependency group of `pyproject.toml`
- GPG key configured for signing
- Node.js + npm for UI builds (only needed for the `ui` package)
- Apache RAT jar for license checking (optional, for verification)

```bash
# Install uv (unless already installed)
curl -LsSf https://astral.sh/uv/install.sh | sh

# Create a virtual environment with build dependencies
uv venv --python 3.11
uv pip install --group release --no-sources
source .venv/bin/activate

# Verify GPG setup
gpg --list-secret-keys

# IMPORTANT: set GPG_TTY so GPG can prompt for passphrase
export GPG_TTY=$(tty)
```

Run the release commands in the activated environment. This installs only
the release tools without creating a root `uv.lock`. Project-mode `uv run`
or `uv sync` can create that file, which blocks signing and tagging in a
checkout where the lockfile is untracked.

Flit records its version in the wheel. Keep the Flit and flit_core pins in
the release group and the inline dependencies of `scripts/apache_release_helper.py`
in sync so release managers and voters use the same tools.

## Building a Release

For UI releases and rebuilds, the helper uses `ui/frontend/.env.local` from
the Apache source archive. It ignores `VITE_*` and `NODE_ENV` from the release
manager’s or voter’s shell so local overrides cannot change the bundled UI
or cause npm to skip build dependencies. Running `npm run build` directly
still honors local settings.

Set these variables for the release you're building:

```bash
export VERSION=1.90.0
export RC=0
export PACKAGE_KEY=hamilton  # one of: hamilton, sdk, lsp, contrib, ui
export APACHE_ID=your_apache_id
```

By default the helper builds the official Apache source, sdist and wheel in
the package's `dist/` directory. It does not sign, create a tag or upload.

```bash
python scripts/apache_release_helper.py --package "$PACKAGE_KEY" "$VERSION" "$RC"
```

Each invocation builds fresh artifacts. Add `--sign` for GPG signatures and
SHA512 checksums, `--tag` to create the local RC tag, or both to rehearse
locally. The helper never pushes a Git tag. An existing tag must match HEAD.

Only after local verification, explicitly stage the signed candidate on SVN.
This requires `--sign`, an Apache ID and either the matching tag or `--tag`.

```bash
python scripts/apache_release_helper.py --package "$PACKAGE_KEY" "$VERSION" "$RC" "$APACHE_ID" --sign --tag --upload
```

Keep the SVN revision printed by the helper in both vote emails. Use the
`svn export` command in the email to get that exact snapshot for verification.

### After the Vote Passes

Once the vote passes, follow these steps to finalize the release.
If you don't have the variables from the build step, set them:

```bash
export VERSION=1.90.0
export RC=0
export PACKAGE_KEY=hamilton
export APACHE_ID=your_apache_id
```

Derived variables used below:

```bash
# apache-hamilton, or apache-hamilton-<key> for the others (e.g., apache-hamilton-sdk)
if [ "${PACKAGE_KEY}" = hamilton ]; then export PACKAGE=apache-hamilton; else export PACKAGE=apache-hamilton-${PACKAGE_KEY}; fi
export REDIRECT=sf-${PACKAGE#apache-}  # e.g., sf-hamilton, sf-hamilton-sdk
export TAG="${PACKAGE}-v${VERSION}-incubating-RC${RC}"
```

#### 1. Promote RC artifacts to the release SVN

```bash
# Copy the numeric SVN revision from both votes.
read -r -p "Approved SVN revision: " SVN_REVISION
# Dry run first to verify
scripts/promote_rc.sh --dry-run ${PACKAGE} ${VERSION} ${RC} --revision "$SVN_REVISION"

# Then promote for real
scripts/promote_rc.sh ${PACKAGE} ${VERSION} ${RC} --revision "$SVN_REVISION"
```

#### 2. Upload to PyPI

Use the verified export from promotion. If local finalization fails after the
SVN copy, recover the files and receipt from the printed paths before uploading.

```bash
APPROVED="release-dist/$PACKAGE/$VERSION"
PACKAGE_UNDERSCORE=$(echo ${PACKAGE} | tr '-' '_')
twine upload "$APPROVED/$PACKAGE_UNDERSCORE-$VERSION-py3-none-any.whl" "$APPROVED/$PACKAGE_UNDERSCORE-$VERSION.tar.gz"
```

#### 3. Build and upload the redirect package

Each `apache-hamilton*` package keeps its old `sf-hamilton*` name on PyPI as a thin redirect that depends on it at the same version: `sf-hamilton`, `sf-hamilton-sdk`, `sf-hamilton-lsp`, `sf-hamilton-contrib` and `sf-hamilton-ui`. Releasing a package means releasing its redirect too, so existing users who `pip install ${REDIRECT}` get the new release, and its extras (e.g., `sf-hamilton[dask]`, `sf-hamilton-contrib[visualization]`) keep working.

Each redirect's directory, `${REDIRECT}-redirect/`, contains a `pyproject.toml.template` with placeholders for the version, the supported Python versions and the name of the package it redirects to. Its build script renders `pyproject.toml` from it with `scripts/render_redirect_pyproject.py`, which fills in the version you pass and copies the supported Python versions and every extra from `${PACKAGE}`'s `pyproject.toml`. It stops if that version is not the one `${PACKAGE}`'s `pyproject.toml` declares, so build it from the release's checkout. It then builds and validates the package:

```bash
${REDIRECT}-redirect/build.sh ${VERSION}

# Upload
twine upload ${REDIRECT}-redirect/dist/$(echo ${REDIRECT} | tr '-' '_')-${VERSION}*
```

#### 4. Sanity check the PyPI uploads

Check each in its own fresh environment, so the redirect has to pull in the release itself:

```bash
# The package itself
pip install ${PACKAGE}==${VERSION}
python -c "from importlib.metadata import version; assert version('${PACKAGE}') == '${VERSION}', version('${PACKAGE}')"

# Its redirect installs the same release
pip install ${REDIRECT}==${VERSION}
python -c "from importlib.metadata import version; assert version('${PACKAGE}') == '${VERSION}', version('${PACKAGE}')"

# When PACKAGE_KEY is hamilton: an extra goes through the redirect
pip install "sf-hamilton[visualization]==${VERSION}"
python -c "import hamilton; import graphviz; print('OK')"
```

#### 5. Send announcement emails

```bash
python scripts/generate_announce_email.py \
    --package ${PACKAGE_KEY} --version ${VERSION} --rc ${RC} \
    --tag ${TAG} \
    --binding-votes 3 --nonbinding-votes 1
```

This generates three outputs:
- **[RESULT][VOTE]** email for `dev@hamilton.apache.org`
- **[ANNOUNCE]** email for `user@hamilton.apache.org`
- **Slack message** for copy-paste

#### 6. Squash-merge the release branch back to main

```bash
git checkout main
git merge --squash release/hamilton/${VERSION}
git commit -m "Release apache-hamilton ${VERSION}"
git push origin main
```

#### 7. Create the final (non-RC) release tag

The RC build created an `-incubating-RC${RC}` tag pointing at the commit the
artifacts were built from (typically on the release branch). After the vote
passes and the release branch is squash-merged to main (step 6), create a
clean, RC-less release tag on the merge commit. This keeps the release tag
reachable from `main` and gives GitHub release pages a sensible name --
ASF mentors flag `-RC`-suffixed tags as poor release names.

`scripts/tag_release.sh` creates an annotated `<package>-v<version>-incubating`
tag on the target commit (default: current `HEAD`, i.e. the squash-merge
commit on main). The original `-RC` tag is left intact as the record of
exactly what was voted on.

```bash
# On main, at the squash-merge commit from step 6:
scripts/tag_release.sh --push ${PACKAGE} ${VERSION}

# Or tag a specific commit / hold off on pushing:
scripts/tag_release.sh --commit <sha> ${PACKAGE} ${VERSION}   # creates locally
git push origin refs/tags/${PACKAGE}-v${VERSION}-incubating   # push when ready
```

For a multi-package release (e.g. the apache-hamilton-{sdk,lsp,ui,contrib}
sub-packages), run it once per package against the same merge commit:

```bash
scripts/tag_release.sh --push apache-hamilton-sdk     0.9.0
scripts/tag_release.sh --push apache-hamilton-lsp     0.2.0
scripts/tag_release.sh --push apache-hamilton-ui      0.0.18
scripts/tag_release.sh --push apache-hamilton-contrib 0.0.9
```

# For Voters: Verifying a Release

If you're voting on a release, you can either use the automated script or follow the
manual steps below.

## Automated Verification

The `scripts/verification-script.sh` script runs all verification steps end-to-end:
downloads from SVN, verifies signatures/checksums, checks license headers, builds
from source, runs tests, and exercises examples.

```bash
scripts/verification-script.sh <version> <rc>
# e.g., scripts/verification-script.sh 1.90.0 0
```

## Manual Verification

### Step 1: Download the Artifacts

```bash
# Set version and RC number
export VERSION=1.90.0  # adjust to the version being voted on
export RC=0
export PACKAGE=apache-hamilton  # or apache-hamilton-sdk, etc.

# The two Python distributions use the normalized package name.
export PYTHON_NAME=$(echo "$PACKAGE" | tr '-' '_')
export SRC_TAR=${PACKAGE}-${VERSION}-incubating-src.tar.gz
export SDIST=${PYTHON_NAME}-${VERSION}.tar.gz
export WHEEL_NAME=${PYTHON_NAME}-${VERSION}-py3-none-any.whl
export EXTRACTED_DIR=${SRC_TAR%.tar.gz}

# Download all artifacts from SVN
svn export https://dist.apache.org/repos/dist/dev/incubator/hamilton/${PACKAGE}/${VERSION}-RC${RC}/ hamilton-rc${RC}
cd hamilton-rc${RC}

# Import the KEYS file
wget https://downloads.apache.org/incubator/hamilton/KEYS
gpg --import KEYS
```

### Step 2: Extract and Set Up

These manual steps apply to core. Its archive excludes the sibling projects
referenced by `tool.uv.sources`. Install the dependency groups with
`--no-sources` and use the activated environment throughout verification.

```bash
# Extract the source archive
tar -xzf ${SRC_TAR}
cd ${EXTRACTED_DIR}/

# Create a fresh environment and install build tools
uv venv --python 3.11 --clean
source .venv/bin/activate
uv pip install --group release --no-sources

# Download Apache RAT for license verification
curl -O https://repo1.maven.org/maven2/org/apache/rat/apache-rat/0.18/apache-rat-0.18.jar
```

### Step 3: Run Automated Verification

The verification script checks GPG signatures, SHA512 checksums, and Apache license headers in one command.
The script looks for artifacts in a `dist/` directory by default, so first copy them there:

```bash
# Copy artifacts into dist/ so the verification script can find them
mkdir -p dist
cp ../${SRC_TAR}* dist/
cp ../${SDIST}* dist/
cp ../${WHEEL_NAME}* dist/

# Verify everything (signatures + checksums + license headers)
python scripts/verify_apache_artifacts.py all --rat-jar apache-rat-0.18.jar
```

You can also run individual checks:

```bash
# Signatures and checksums only
python scripts/verify_apache_artifacts.py signatures

# License headers only
python scripts/verify_apache_artifacts.py licenses --rat-jar apache-rat-0.18.jar

# Validate wheel metadata
python scripts/verify_apache_artifacts.py twine-check

# Inspect artifact contents
python scripts/verify_apache_artifacts.py list-contents dist/${SRC_TAR}
python scripts/verify_apache_artifacts.py list-contents dist/${SDIST}
python scripts/verify_apache_artifacts.py list-contents dist/${WHEEL_NAME}
```

### Step 4: Build from Source

```bash
# Build the wheel from source
flit build --no-use-vcs

# Install the wheel you just built
uv pip install dist/${WHEEL_NAME}
```

### Step 5: Run Tests

```bash
# Install test dependencies
uv pip install --group test --no-sources pytest-timeout

# Run core unit tests
python -m pytest tests/ -x -q

# Run plugin tests
# Note: some plugin tests require optional dependencies (ray, spark, vaex).
# Exclude any that are not installed in your environment:
python -m pytest plugin_tests/ -x -q \
    --ignore=plugin_tests/h_ray \
    --ignore=plugin_tests/h_spark \
    --ignore=plugin_tests/h_vaex
```

### Step 6: Run Examples

The source archive includes representative examples to verify Hamilton works end-to-end.

```bash
# Hello World (no extra deps)
python examples/hello_world/my_script.py

# Data Quality with Pandera (must run from its directory for CSV data file)
cd examples/data_quality/simple
python run.py
cd ../../..

# Function Reuse
python examples/reusing_functions/main.py

# Schema Validation
python examples/schema/dataflow.py

# Materialization (Pandas)
python examples/pandas/materialization/my_script.py
```

### Manual Signature Verification (alternative to Step 3)

If you prefer to verify signatures and checksums manually instead of using the verification script:

```bash
# From the hamilton-rc${RC}/ directory (before extracting)

# Verify GPG signatures
gpg --verify ${SRC_TAR}.asc ${SRC_TAR}
gpg --verify ${SDIST}.asc ${SDIST}
gpg --verify ${WHEEL_NAME}.asc ${WHEEL_NAME}

# Verify SHA512 checksums
# Note: the .sha512 files contain only the raw hash (no filename),
# so `shasum -c` won't work. Compare hashes manually instead:
echo "$(cat ${SRC_TAR}.sha512)  ${SRC_TAR}" | shasum -a 512 -c -
echo "$(cat ${SDIST}.sha512)  ${SDIST}" | shasum -a 512 -c -
echo "$(cat ${WHEEL_NAME}.sha512)  ${WHEEL_NAME}" | shasum -a 512 -c -
```

# Local Development

For local wheel building/testing without signing or the full release process:

```bash
uv venv --python 3.11
uv pip install --group release --no-sources
source .venv/bin/activate

# Build both sdist and wheel
flit build --no-use-vcs

# Or just the wheel
flit build --no-use-vcs --format wheel

# Install and test locally
uv pip install dist/apache_hamilton-*.whl
python -c "import hamilton; print(hamilton.version.VERSION)"
```

## Rehearse all five releases locally

From the repository root, run the same signed release checks for core, SDK,
UI, LSP and Contrib. Install Git, uv, GnuPG, Java 17, curl and Node.js 24
with npm first. The suite downloads Apache RAT once, checks legal files
and scans both source archives. Allow network access for dependencies.

```bash
uv run --no-project --python 3.11 --with pytest python -m pytest -v tests/test_release_packages.py
```

For each package, pytest clones the current commit, installs the release
group and runs the helper with `--sign --tag` using a temporary GPG key. It checks the
nine files and the local tag, rebuilds from the source archive and compares
both Python distributions. No tag is pushed and nothing is staged on SVN.
Commit changes before testing them. Ordinary `pytest tests/` runs omit
these builds.

The LSP rehearsal also builds a wheel directly from the sdist with Flit and
checks its license. Separate failure cases check that the verifier rejects
altered LSP artifacts and a corrupt RAT JAR, and that a failed signing retry
preserves the previous core release without creating a tag.

To rehearse one package, select its pytest case, for example
`'tests/test_release_packages.py::test_complete_release[ui]'`.
