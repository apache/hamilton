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

# Fully self-contained verification of apache-hamilton-lsp.
# Downloads from SVN (or uses local artifacts), verifies signatures,
# checks licenses, builds from source, and runs functional tests.
#
# Usage:
#   ./verify_lsp.sh <version> <rc>                    # download from SVN
#   ./verify_lsp.sh <version> <rc> <artifacts_dir>    # use local artifacts
#   ./verify_lsp.sh 0.2.0 0
#   ./verify_lsp.sh 0.2.0 0 ./lsp-rc0

set -euo pipefail

VERSION="${1:-}"
RC="${2:-}"
ARTIFACTS_DIR="${3:-}"

if [ -z "$VERSION" ] || [ -z "$RC" ]; then
    echo "Usage: $0 <version> <rc> [artifacts_dir]"
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# Check prerequisites
for cmd in gpg java uv svn; do
    if ! command -v "$cmd" > /dev/null 2>&1; then
        echo "ERROR: $cmd is required but not found. Please install it."
        exit 1
    fi
done
PACKAGE="apache-hamilton-lsp"
SRC_TAR="${PACKAGE}-${VERSION}-incubating-src.tar.gz"
WHEEL="apache_hamilton_lsp-${VERSION}-py3-none-any.whl"

echo "=== Verifying ${PACKAGE} ${VERSION}-RC${RC} ==="

# --- Step 1: Get artifacts ---
if [ -z "$ARTIFACTS_DIR" ]; then
    ARTIFACTS_DIR="/tmp/verify-lsp-artifacts-$$"
    echo "Downloading from SVN..."
    svn export -q "https://dist.apache.org/repos/dist/dev/incubator/hamilton/${PACKAGE}/${VERSION}-RC${RC}/" "$ARTIFACTS_DIR"
fi

# Resolve to an absolute path: later steps cd into /tmp, which would break
# a relative artifacts dir.
ARTIFACTS_DIR="$(cd "$ARTIFACTS_DIR" && pwd)"

echo "Artifacts: $ARTIFACTS_DIR"
ls "$ARTIFACTS_DIR"/*.tar.gz "$ARTIFACTS_DIR"/*.whl 2>/dev/null || { echo "ERROR: No artifacts found"; exit 1; }

# --- Step 2: GPG signatures ---
echo ""
echo "--- Verifying GPG signatures ---"
curl -sO https://downloads.apache.org/incubator/hamilton/KEYS
gpg --import KEYS 2>/dev/null || true

for artifact in "$ARTIFACTS_DIR"/*.tar.gz "$ARTIFACTS_DIR"/*.whl; do
    [ -f "$artifact" ] || continue
    if gpg --verify "${artifact}.asc" "$artifact" 2>&1 | grep -q "Good signature"; then
        echo "  ✓ GPG OK: $(basename "$artifact")"
    else
        echo "  ✗ GPG FAILED: $(basename "$artifact")"
        exit 1
    fi
done

# --- Step 3: SHA512 checksums ---
echo ""
echo "--- Verifying SHA512 checksums ---"
for artifact in "$ARTIFACTS_DIR"/*.tar.gz "$ARTIFACTS_DIR"/*.whl; do
    [ -f "$artifact" ] || continue
    expected=$(cat "${artifact}.sha512")
    actual=$(shasum -a 512 "$artifact" | awk '{print $1}')
    if [ "$expected" = "$actual" ]; then
        echo "  ✓ SHA512 OK: $(basename "$artifact")"
    else
        echo "  ✗ SHA512 MISMATCH: $(basename "$artifact")"
        exit 1
    fi
done

# --- Step 4: Apache RAT license check ---
echo ""
echo "--- Checking license headers (Apache RAT) ---"
RAT_JAR="${SCRIPT_DIR}/../apache-rat-0.15.jar"
if [ ! -f "$RAT_JAR" ]; then
    RAT_JAR="/tmp/apache-rat-0.15.jar"
    [ -f "$RAT_JAR" ] || curl -sO -o "$RAT_JAR" https://repo1.maven.org/maven2/org/apache/rat/apache-rat/0.15/apache-rat-0.15.jar
fi
RAT_EXCLUDES="${SCRIPT_DIR}/../../.rat-excludes"

extract_dir="/tmp/rat-lsp-$$"
mkdir -p "$extract_dir"
tar xzf "$ARTIFACTS_DIR/$SRC_TAR" -C "$extract_dir"
unknown=$(java -jar "$RAT_JAR" -E "$RAT_EXCLUDES" -d "$extract_dir" 2>&1 | grep -c "!?????" || true)
if [ "$unknown" -eq 0 ]; then
    echo "  ✓ All files have approved licenses"
else
    echo "  ✗ ${unknown} file(s) missing license headers"
    java -jar "$RAT_JAR" -E "$RAT_EXCLUDES" -d "$extract_dir" 2>&1 | grep "!?????"
    rm -rf "$extract_dir"
    exit 1
fi
rm -rf "$extract_dir"

# --- Step 5: Build from source ---
echo ""
echo "--- Building from source ---"
build_dir="/tmp/build-lsp-$$"
mkdir -p "$build_dir"
tar xzf "$ARTIFACTS_DIR/$SRC_TAR" -C "$build_dir"
src_dir="$build_dir/${SRC_TAR%.tar.gz}"
if (cd "$src_dir" && uv run --no-project --with flit --with twine python \
        scripts/apache_release_helper.py --rebuild --package lsp "$VERSION" "$RC"); then
    echo "  ✓ Built from source successfully"
else
    echo "  ✗ Build from source failed"
    rm -rf "$build_dir"
    exit 1
fi
rm -rf "$build_dir"

# --- Step 6: Functional verification ---
echo ""
echo "--- Functional verification ---"
VENV_DIR="/tmp/verify-lsp-func-$$"
uv venv "$VENV_DIR" --python 3.12 -q
source "$VENV_DIR/bin/activate"
cd /tmp  # prevent '' in sys.path from resolving local hamilton checkout

uv pip install -q "$ARTIFACTS_DIR/$WHEEL" "apache-hamilton[visualization]"

python -c "from hamilton_lsp import __version__; assert __version__ == '${VERSION}'"
echo "  ✓ Version correct"

# LSP initialize request
python -c "
import subprocess, json, os

proc = subprocess.Popen(
    ['hamilton-lsp'],
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
)

request = json.dumps({
    'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
    'params': {'capabilities': {}, 'rootUri': 'file:///tmp', 'processId': os.getpid()}
})
msg = f'Content-Length: {len(request)}\r\n\r\n{request}'
proc.stdin.write(msg.encode())
proc.stdin.flush()

while True:
    line = proc.stdout.readline()
    if line.strip() == b'':
        break
    if b'Content-Length' in line:
        content_length = int(line.split(b':')[1].strip())

body = proc.stdout.read(content_length)
proc.kill()
proc.wait()

resp = json.loads(body)
caps = resp.get('result', {}).get('capabilities', {})
assert 'textDocumentSync' in caps, f'Missing capabilities, got: {list(caps.keys())}'
"
echo "  ✓ LSP responds to initialize"

deactivate
rm -rf "$VENV_DIR"

echo ""
echo "=== ${PACKAGE} ${VERSION}-RC${RC}: ALL CHECKS PASSED ==="
