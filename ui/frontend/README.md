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

# Apache Hamilton UI frontend

## Dev setup

- If you run against local it should work.
- If you run against prod you need to set up CORS support (https://chrome.google.com/webstore/detail/allow-cors-access-control/lhobafahddgcelffkeicbaginigeejlf). Click enable on the chrome extension
- Set up husky by running: `npm run configure-husky` in the `frontend/` directory

## Code generation

To generate the code for the typescript backend client, run : `npx @rtk-query/codegen-openapi openapi-config.json` from
the `frontend` directory, while the backend is running on localhost:8000.

## Reviewing bundled licenses

From `ui/frontend`, run `npm ci`, `npm run build`, then `npm run licenses`.
Python 3.11 or later is required. The last command generates
`build/THIRD-PARTY-LICENSES.txt` from the current build. The release helper runs
`python3 check_licenses.py --wheel PATH` with the same npm installation before
signing. It regenerates the expected credits from the wheel’s own bundle and
fails if the packaged file is missing or differs.

The generator reads every emitted JavaScript source map and the CSS inputs.
It also accounts for the Rolldown runtime, Vite preload helper, Tailwind plugins
and React Icons families. The npm package for
`@uiw/react-json-view` omits its [upstream MIT text](https://github.com/uiwjs/react-json-view/blob/main/LICENSE),
so we include that version's attribution in `uiw-license.txt`.

Keep source paths in the maps for package discovery and exclude embedded source
text from the wheel. Tailwind and Vite share `tailwind-plugins.json` so the
wheel records the plugins used to generate CSS. For MIT icon families,
`icon-licenses/<family>.txt` contains the source URL and upstream notice.
On React Icons updates, compare the versions in its README with these sources
and review the credits for the CC BY icons in the backend README.

Review new dependencies against the [ASF licensing guidelines](https://www.apache.org/legal/resolved.html),
including upstream NOTICE obligations and individual icon family terms.
Check standalone and embedded assets such as images and fonts manually and
add any required credits. The generator rejects unknown package licenses and
missing license texts.
