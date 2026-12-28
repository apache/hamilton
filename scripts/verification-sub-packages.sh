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

# For packages with different RC numbers, run verify-sub-packages/verify_KEY.sh individually.
set -euo pipefail

if [[ $# -ne 5 || ! "$1" =~ ^[0-9]+$ ]]; then
    echo "Usage: $0 RC SDK_VERSION@REV UI_VERSION@REV LSP_VERSION@REV CONTRIB_VERSION@REV" >&2
    exit 2
fi
RC="$1"
shift
for version in "$@"; do
    if [[ ! "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+@[1-9][0-9]*$ ]]; then
        echo "Expected version@revision, got $version" >&2
        exit 2
    fi
done

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
for key in sdk ui lsp contrib; do
    bash "$SCRIPT_DIR/verify-sub-packages/verify_$key.sh" "${1%@*}" "$RC" --revision "${1#*@}"
    shift
done
echo "Finished verifying all four subpackages for RC$RC."
