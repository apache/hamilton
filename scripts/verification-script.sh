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

# Verify the core candidate, then run the core test suite from its official source.
set -euo pipefail
source "$(dirname "$0")/verify_candidate.sh"
verify_hamilton_candidate hamilton "$@"

cd "$WORK_DIR"
uv venv --python "$PYTHON_VERSION" venv
uv pip install --python venv/bin/python "$ARTIFACTS_DIR/$WHEEL"
venv/bin/python -I -c "import hamilton; from importlib.metadata import version; assert version('apache-hamilton') == '$VERSION'"

tar -xzf "$ARTIFACTS_DIR/$SRC_TAR"
cd "${SRC_TAR%.tar.gz}"
uv venv --python "$PYTHON_VERSION"
# Core ships separately from the local projects in tool.uv.sources.
source .venv/bin/activate
uv pip install --group test --no-sources pytest-timeout .
python -m pytest tests/ -q \
    --deselect tests/plugins/test_plotly_extensions.py::test_plotly_static_writer \
    --timeout=120
python -m pytest plugin_tests/ -q \
    --ignore=plugin_tests/h_ray \
    --ignore=plugin_tests/h_spark \
    --ignore=plugin_tests/h_vaex \
    --timeout=120

python examples/hello_world/my_script.py
python examples/reusing_functions/main.py
python examples/schema/dataflow.py
(cd examples/data_quality/simple && python run.py)
python examples/pandas/materialization/my_script.py
echo "Finished automated checks for $PACKAGE $VERSION RC$RC. Review the release before voting."
