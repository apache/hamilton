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

# Release verification of apache-hamilton-ui.
# Downloads from SVN (or uses local artifacts), verifies signatures,
# checks licenses, builds from source, and runs functional tests.
#
# Usage:
#   ./verify_ui.sh <version> <rc> --revision NUMBER  # download from SVN
#   ./verify_ui.sh <version> <rc> <artifacts_dir>    # use local artifacts
#   ./verify_ui.sh 0.0.18 0 --revision 12345
#   ./verify_ui.sh 0.0.18 0 ./ui-rc0

set -euo pipefail

source "$(dirname "$0")/../verify_candidate.sh"
verify_hamilton_candidate ui "$@"

# Functional verification of the signed wheel outside the checkout
echo ""
echo "--- Functional verification ---"
VENV_DIR="$WORK_DIR/venv"
HAMILTON_BASE_DIR="$WORK_DIR/ui-data"
PORT="${HAMILTON_VERIFY_PORT:-8241}"
[[ "$PORT" =~ ^[0-9]+$ ]] || { echo "Invalid UI port" >&2; exit 2; }

uv venv "$VENV_DIR" --python "$PYTHON_VERSION" -q
source "$VENV_DIR/bin/activate"
cd "$WORK_DIR"  # prevent '' in sys.path from resolving local hamilton checkout

uv pip install -q "$ARTIFACTS_DIR/$WHEEL" apache-hamilton packaging

python -c "import importlib.metadata; assert importlib.metadata.version('apache-hamilton-ui') == '${VERSION}'"
echo "  ✓ Version correct"

# Start server in mini mode
mkdir -p "$HAMILTON_BASE_DIR/blobs" "$HAMILTON_BASE_DIR/db"
HAMILTON_BASE_DIR="$HAMILTON_BASE_DIR" python -m hamilton.cli ui --settings-file mini --no-open --port $PORT > /dev/null 2>&1 &
UI_PID=$!
trap 'kill "$UI_PID" 2>/dev/null || true; wait "$UI_PID" 2>/dev/null || true' EXIT

# Wait for server to be ready
echo "  Waiting for server..."
for i in $(seq 1 15); do
    kill -0 "$UI_PID"
    if python -c "import urllib.request; urllib.request.urlopen('http://localhost:${PORT}/api/ping')" 2>/dev/null; then
        break
    fi
    sleep 2
done

# Health check
health=$(python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:${PORT}/api/ping').read().decode())" 2>/dev/null || echo "FAIL")
if [ "$health" = "ok" ]; then
    echo "  ✓ Health check OK"
else
    echo "  ✗ Health check FAILED (got: $health)"
    deactivate; rm -rf "$VENV_DIR" "$HAMILTON_BASE_DIR"
    exit 1
fi

# Frontend check
python -c "
import importlib.util, sys, urllib.request, urllib.error
from pathlib import Path

spec = importlib.util.find_spec('hamilton_ui')
pkg_dir = Path(spec.origin).parent
index_html = pkg_dir / 'build' / 'index.html'
if not index_html.exists():
    print(f'  ✗ Frontend not bundled in wheel (missing {index_html})', file=sys.stderr)
    sys.exit(1)

try:
    resp = urllib.request.urlopen('http://localhost:${PORT}/')
    html = resp.read().decode()
    assert '<div id=\"root\"' in html or '<html' in html.lower(), 'No HTML served'
except urllib.error.HTTPError as e:
    print(f'  ✗ GET / returned HTTP {e.code} — server error despite bundled frontend', file=sys.stderr)
    sys.exit(1)
"
echo "  ✓ Frontend serves HTML"

kill "$UI_PID"
wait "$UI_PID" || true
trap - EXIT
deactivate
rm -rf "$VENV_DIR" "$HAMILTON_BASE_DIR"

echo ""
echo "=== ${PACKAGE} ${VERSION}-RC${RC}: ALL CHECKS PASSED ==="
