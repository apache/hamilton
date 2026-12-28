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

# Releasing Apache Hamilton

Use a clean checkout at the release commit. Run commands from its root.
Each package has its own version, Git tags, votes and SVN directories.
Release core first if a subpackage depends on a new core version.

| Python package | Helper key | Build directory | Legacy redirect |
| --- | --- | --- | --- |
| `apache-hamilton` | `hamilton` | `.` | `sf-hamilton` |
| `apache-hamilton-sdk` | `sdk` | `ui/sdk` | `sf-hamilton-sdk` |
| `apache-hamilton-ui` | `ui` | `ui/backend` | `sf-hamilton-ui` |
| `apache-hamilton-lsp` | `lsp` | `dev_tools/language_server` | `sf-hamilton-lsp` |
| `apache-hamilton-contrib` | `contrib` | `contrib` | `sf-hamilton-contrib` |

## What goes to SVN and PyPI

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

Each of the three files has a detached `.asc` signature and a `.sha512` file
on SVN. The Python distributions reuse the version in the project metadata.
Use the release helper for official builds. A direct Flit build of the UI
omits compiled frontend assets.

Each artifact carries a license, `NOTICE` and `DISCLAIMER`. Core uses
`LICENSE-python` as its packaged license because the curated source excludes
the scikit-learn example.
The LSP sdist includes a pygls-derived test, so its `LICENSE` credits pygls.
Wheels omit the test. Keep `LICENSE-wheel` in the sdist and in the LSP
`project.license-files` setting so plain Flit builds select the wheel text.
Flit packages `LICENSE-wheel` directly in both the LSP and UI release wheels.

The UI source tarball includes the frontend, lockfile and backend needed to
rebuild the wheel. The UI wheel includes compiled assets and third-party
attributions in `hamilton_ui/build/THIRD-PARTY-LICENSES.txt`. The release helper
generates these credits from the compiled bundle and checks the packaged file
before signing. Both builds and rebuilds use `ui/frontend/.env.local` from the
archive and ignore `VITE_*` and `NODE_ENV` from the caller's shell.
Review the shipped files against the
[ASF licensing guidance](https://infra.apache.org/licensing-howto.html).

## Prepare a candidate

Install Git, Python 3.11+, [uv](https://docs.astral.sh/uv/), GnuPG, curl, Java 17,
Subversion including `svnmucc`, and Node.js 24 with npm for UI builds. Use
the same Python and build tool versions for the original build and rebuild.
Keep the Flit and flit_core pins in the release group, the inline dependencies of
`apache_release_helper.py` and `verify_rebuild.py` in sync.
Make sure your signing key is published in
[Hamilton KEYS](https://downloads.apache.org/incubator/hamilton/KEYS) and that
the SVN dev and release package directories exist. See [setup_keys.sh](setup_keys.sh).

Replace the example values with those of the candidate. Set `BUILD_DIR`
from the package table. Commit the version bump before running the helper.

```bash
PACKAGE_KEY=hamilton
BUILD_DIR=.
VERSION=1.90.0
RC=0
APACHE_ID=your_apache_id
PACKAGE=apache-hamilton
if [ "$PACKAGE_KEY" != hamilton ]; then PACKAGE="$PACKAGE-$PACKAGE_KEY"; fi
PYTHON_NAME=$(echo "$PACKAGE" | tr '-' '_')
REDIRECT=$(echo "$PACKAGE" | sed 's/^apache-/sf-/')
RC_TAG="$PACKAGE-v$VERSION-incubating-RC$RC"
uv venv --python 3.12
uv pip install --group release --no-sources
source .venv/bin/activate
gpg --list-secret-keys
export GPG_TTY="$(tty)"
```

Keep the environment activated for the release commands. Installing the
release group with `uv pip` avoids generating an untracked root `uv.lock`,
which would block signing and tagging.

Run the helper without action flags to build all three artifacts locally.
Each invocation builds fresh files from HEAD. It replaces earlier distributions
and their signature and checksum files for the same package in `dist/`.

- Add `--sign` to sign locally and write SHA512 checksums.
- Add `--tag` to create a local RC tag after the build succeeds. A matching
  tag can be reused. The helper never pushes tags.
- Combine `--sign --tag` for a local rehearsal. Only `--upload` writes to SVN.
  Uploading requires signing, an Apache ID and either a matching local RC tag
  or the explicit `--tag` flag.

```bash
python scripts/apache_release_helper.py --package "$PACKAGE_KEY" "$VERSION" "$RC"
RAT_JAR="$(mktemp -d)/apache-rat-0.18.jar"
curl -fsSL -o "$RAT_JAR" https://repo1.maven.org/maven2/org/apache/rat/apache-rat/0.18/apache-rat-0.18.jar
python scripts/verify_apache_artifacts.py licenses --artifacts-dir "$BUILD_DIR/dist" --rat-jar "$RAT_JAR"
python scripts/verify_rebuild.py --package "$PACKAGE_KEY" "$VERSION" --artifacts-dir "$BUILD_DIR/dist"
```

The verifier checks the RAT JAR digest before execution. Inspect the reports
and resolve any unexplained inclusions, exclusions or mismatches. Review CI
for the exact commit, then stage a signed candidate with the release manager's
credentials. Confirm the helper's local tag points to that commit before pushing.

```bash
python scripts/apache_release_helper.py --package "$PACKAGE_KEY" "$VERSION" "$RC" "$APACHE_ID" --sign --tag --upload
git rev-parse HEAD "$RC_TAG^{commit}"
git push origin "refs/tags/$RC_TAG"
```

## For voters: verifying a release

Read the [ASF release policy](https://www.apache.org/legal/release-policy.html)
and [Incubator requirements](https://incubator.apache.org/policy/incubation.html).
Binding voters must independently download, verify, build and test the signed
source on their own hardware. Check the vote email's RC tag, commit, signer
fingerprint, SVN URL and numeric revision before running the candidate's build scripts. Use a
clean environment without publishing credentials.

Run the applicable command from a checkout of the RC tag. All scripts accept
a directory of signed artifacts as the third argument in place of
`--revision NUMBER`. Use only an export of the revision in the vote email.
They otherwise export the candidate from SVN, use a temporary GPG keyring,
verify all three signatures and SHA512 checksums, check legal files, run
RAT 0.18 on both tarballs and rebuild from the official source. Rebuilds
run in a separate directory. The verifier compares the decompressed sdist tar stream
and each wheel file, including `RECORD`. Differences in gzip compression, ZIP
compression, member order in the ZIP and ZIP timestamps are ignored. If both
distributions differ, the verifier reports both failures in one run.

The core verifier installs test dependencies with `--no-sources` because the
archive excludes the sibling projects referenced by `tool.uv.sources`.

```bash
# Use the SVN revision from the vote for this package.
read -r -p "SVN revision from the vote: " SVN_REVISION
# Core
scripts/verification-script.sh "$VERSION" "$RC" --revision "$SVN_REVISION"

# Individual subpackage (PACKAGE_KEY is sdk, ui, lsp or contrib)
scripts/verify-sub-packages/verify_"$PACKAGE_KEY".sh "$VERSION" "$RC" --revision "$SVN_REVISION"

# For a shared RC number, set each *_REV from its own package vote.
scripts/verification-sub-packages.sh "$RC" "$SDK_VERSION@$SDK_REV" "$UI_VERSION@$UI_REV" \
  "$LSP_VERSION@$LSP_REV" "$CONTRIB_VERSION@$CONTRIB_REV"
```

Set `PYTHON_VERSION` to change the default 3.12 interpreter. Set `RAT_JAR`
to reuse a pinned JAR. The scripts print the temporary directory so you can
inspect the XML reports and remove the workspace after review. For core,
the checks run examples and omit the browser-dependent Plotly static writer
and optional Ray, Spark and Vaex plugin suites. Run any additional tests
needed for the change. See [subpackage acceptance tests](verify-sub-packages.md).

To inspect a downloaded candidate manually, set `ARTIFACTS_DIR` to the SVN
export. Verify the key fingerprint independently before importing it.
Run the rebuild only after the signatures and legal review pass.

```bash
python scripts/verify_apache_artifacts.py all --artifacts-dir "$ARTIFACTS_DIR" --rat-jar "$RAT_JAR"
python scripts/verify_apache_artifacts.py list-contents "$ARTIFACTS_DIR/$PACKAGE-$VERSION-incubating-src.tar.gz"
python scripts/verify_rebuild.py --package "$PACKAGE_KEY" "$VERSION" --artifacts-dir "$ARTIFACTS_DIR"
```

Check for unexpected binaries, missing sources and notices, third-party
licenses, and any unexplained RAT exclusions. Report what you tested,
including failures, local changes and skipped checks. Automated checks do
not cast votes.

## Call and close the votes

Review the helper's vote draft, add the change list, signer fingerprint,
commit and UTC closing time. Call for PPMC endorsement on
`dev@hamilton.apache.org` and IPMC approval on `general@incubator.apache.org`.
Allow at least 72 hours for a normal vote. For sequential votes, include
the PPMC result link in the IPMC request. Keep the same staging revision in both votes.
Review objections and document their disposition. If changes are needed,
cancel the candidate and increment the RC number.

Each body needs at least three member +1 votes and more member +1 than
member -1 votes. Only IPMC members cast binding votes for ASF approval.
Record the five counts explicitly for each vote. Use `--result ppmc` for
the dev vote and `--result ipmc` for the general vote. The two member
counts are for the selected body. The script prints one draft at a time.

```bash
python scripts/generate_announce_email.py --package "$PACKAGE_KEY" --version "$VERSION" --rc "$RC" \
  --result ppmc --vote-thread "$VOTE_THREAD" \
  --binding-votes "$MEMBER_YES" --binding-against "$MEMBER_NO" \
  --nonbinding-votes "$OTHER_YES" --nonbinding-against "$OTHER_NO" --abstentions "$ABSTENTIONS"
```

Review the tally against each thread, fill in your name and send the results
to the corresponding lists. Keep both result links with the release record.
**Stop unless both votes passed for the same candidate.**

## Promote and publish

Run promotion in the checkout containing the RC tag with the signer's key
in your keyring. Compare the dry-run record, hashes, SVN revision and signer
to the approved candidate before confirming the server-side copy. Promotion
preserves the RC and writes the verified files to a new directory, alongside
a JSON receipt at `release-dist/PACKAGE/VERSION.json`.

```bash
# Confirm that both votes identify this same SVN revision.
read -r -p "Approved SVN revision: " SVN_REVISION
scripts/promote_rc.sh --dry-run "$PACKAGE" "$VERSION" "$RC" --revision "$SVN_REVISION"
scripts/promote_rc.sh "$PACKAGE" "$VERSION" "$RC" --revision "$SVN_REVISION"
APPROVED="release-dist/$PACKAGE/$VERSION"
twine upload "$APPROVED/$PYTHON_NAME-$VERSION.tar.gz" "$APPROVED/$PYTHON_NAME-$VERSION-py3-none-any.whl"
```

If local finalization fails after promotion, recover the files and receipt from
the printed paths. If the commit outcome is uncertain, check release SVN first.
If upload fails, compare the existing PyPI files against the receipt before
retrying a missing upload. Preserve the verified export. Avoid rebuilding or
rerunning promotion for a version that was already copied.

Build the matching redirect from the same release checkout. Check its exact
pin, Python requirements and extras. Verify the public downloads against the
signed SVN files and test both package names in fresh environments.

```bash
"$REDIRECT-redirect/build.sh" "$VERSION"
twine upload "$REDIRECT-redirect/dist/"*.tar.gz "$REDIRECT-redirect/dist/"*.whl
python scripts/release_publication.py verify-pypi "$PACKAGE" "$VERSION"
for NAME in "$PACKAGE" "$REDIRECT"; do
    uv run --no-project --isolated --with "$NAME==$VERSION" python -I -c \
        "from importlib.metadata import version; assert version('$PACKAGE') == '$VERSION'"
done
```

Merge the release branch through the usual reviewed PR. Confirm the release
inputs match the RC before tagging the merge commit. Keep the RC tag for
provenance. Repeat for each package and create the GitHub release page for
the final tag. Once downloads are available, review the announcement and
Slack drafts before sharing them.

```bash
scripts/tag_release.sh --commit "$MERGE_SHA" --push "$PACKAGE" "$VERSION"
python scripts/generate_announce_email.py --package "$PACKAGE_KEY" --version "$VERSION" --rc "$RC" --announce
```

## Retire superseded releases

After the replacement is live, confirm the superseded version's three
artifacts, signatures and checksums are intact in the
[Apache archive](https://archive.apache.org/dist/incubator/hamilton/).
Compare them with the old receipt. Follow the
[distribution policy](https://infra.apache.org/release-distribution.html)
and update historical download links to the archive. Review the exact
version directory with `svn list` before removing that superseded directory
from `dist/release` with `svn delete` and a descriptive commit message.
Never delete the current release, project KEYS, archived copy or PyPI files.
Clean up staged RC directories separately after retaining the vote records.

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
