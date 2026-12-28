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

# Release verification of apache-hamilton-lsp.
# Downloads from SVN (or uses local artifacts), verifies signatures,
# checks licenses, builds from source, and runs functional tests.
#
# Usage:
#   ./verify_lsp.sh <version> <rc> --revision NUMBER  # download from SVN
#   ./verify_lsp.sh <version> <rc> <artifacts_dir>    # use local artifacts
#   ./verify_lsp.sh 0.2.0 0 --revision 12345
#   ./verify_lsp.sh 0.2.0 0 ./lsp-rc0

set -euo pipefail

source "$(dirname "$0")/../verify_candidate.sh"
verify_hamilton_candidate lsp "$@"

# Functional verification of the signed wheel outside the checkout
echo ""
echo "--- Functional verification ---"
VENV_DIR="$WORK_DIR/venv"
uv venv "$VENV_DIR" --python "$PYTHON_VERSION" -q
source "$VENV_DIR/bin/activate"
cd "$WORK_DIR"  # prevent '' in sys.path from resolving local hamilton checkout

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
