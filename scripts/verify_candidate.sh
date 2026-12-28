#!/usr/bin/env bash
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

# Sourced by the core and subpackage voter scripts. Keep downloaded artifacts
# outside the checkout and use a fresh directory for each independent rebuild.
verify_hamilton_candidate() {
    local key="$1" scripts rat file
    shift
    VERSION="${1:-}"
    RC="${2:-}"
    local revision=""
    if [[ $# -eq 4 && "$3" == --revision && "$4" =~ ^[1-9][0-9]*$ ]]; then
        revision="$4"
    elif [[ $# -ne 3 || ! -d "${3:-}" ]]; then
        echo "Usage: $0 VERSION RC (--revision NUMBER | artifacts_dir)" >&2
        return 2
    fi
    if [[ ! "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ || ! "$RC" =~ ^[0-9]+$ ]]; then
        echo "Expected a version such as 1.90.0 and a numeric RC" >&2
        return 2
    fi
    scripts="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    PACKAGE="apache-hamilton"
    if [[ "$key" != hamilton ]]; then
        PACKAGE="$PACKAGE-$key"
    fi
    PYTHON_VERSION="${PYTHON_VERSION:-3.12}"
    SRC_TAR="$PACKAGE-$VERSION-incubating-src.tar.gz"
    SDIST="${PACKAGE//-/_}-$VERSION.tar.gz"
    WHEEL="${PACKAGE//-/_}-$VERSION-py3-none-any.whl"
    WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/hamilton-$key-XXXXXXXX")"
    ARTIFACTS_DIR="$WORK_DIR/artifacts"
    echo "Verifying $PACKAGE $VERSION RC$RC in $WORK_DIR"
    if [[ $# -eq 3 ]]; then
        mkdir "$ARTIFACTS_DIR"
        for file in "$SRC_TAR" "$SDIST" "$WHEEL"; do
            cp "$3/$file" "$3/$file.asc" "$3/$file.sha512" "$ARTIFACTS_DIR/"
        done
    else
        svn export -q --ignore-externals "https://dist.apache.org/repos/dist/dev/incubator/hamilton/$PACKAGE/$VERSION-RC$RC@$revision" "$ARTIFACTS_DIR"
    fi

    for file in "$SRC_TAR" "$SDIST" "$WHEEL"; do
        if [[ ! -s "$ARTIFACTS_DIR/$file" ]]; then
            echo "Expected artifact missing or empty: $file" >&2
            return 1
        fi
    done
    rat="${RAT_JAR:-$WORK_DIR/apache-rat-0.18.jar}"
    if [[ ! -f "$rat" ]]; then
        curl -fsSL -o "$rat" https://repo1.maven.org/maven2/org/apache/rat/apache-rat/0.18/apache-rat-0.18.jar
    fi
    # Trust only project KEYS for this check. Do not add downloaded keys to
    # the voter's own keyring. Independently confirm the signer's fingerprint.
    (
        export GNUPGHOME="$WORK_DIR/gnupg"
        mkdir -m 700 "$GNUPGHOME"
        curl -fsSL https://downloads.apache.org/incubator/hamilton/KEYS | gpg --batch --import
        uv run --no-project --python "$PYTHON_VERSION" python "$scripts/verify_apache_artifacts.py" \
            signatures --artifacts-dir "$ARTIFACTS_DIR"
    )
    uv run --no-project --python "$PYTHON_VERSION" python "$scripts/verify_apache_artifacts.py" \
        licenses --artifacts-dir "$ARTIFACTS_DIR" --rat-jar "$rat"
    uv run --no-project --python "$PYTHON_VERSION" \
        "$scripts/verify_rebuild.py" --package "$key" "$VERSION" --artifacts-dir "$ARTIFACTS_DIR"
}
