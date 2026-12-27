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
Python 3.11 or later is required. The last command checks the committed
`bundle-licenses.json` and writes `build/THIRD-PARTY-LICENSES.txt` for the wheel.
Run `python3 check_licenses.py --wheel PATH` with the same npm installation
to verify the wheel using its own source maps and attribution file.

The inventory covers every emitted JavaScript source map, the generated
Rolldown runtime, Vite preload helper, stylesheet inputs, Tailwind plugins, react-icons
families and hashes of standalone assets. The npm package for
`@uiw/react-json-view` omits its [upstream MIT text](https://github.com/uiwjs/react-json-view/blob/main/LICENSE),
so we include that version's attribution in `uiw-license.txt`.

Keep source paths in the maps for inventory checks and exclude embedded source
text from the wheel. Tailwind and Vite share `tailwind-plugins.json` so the
wheel records the plugins used to generate CSS. For MIT icon families,
`icon-licenses/<family>.txt` contains the source URL and upstream notice.
On React Icons updates, compare the versions in its README with these sources
and review the credits for the CC BY icons in the backend README.

When the check flags drift, run `npm run licenses -- --update` locally.
Inspect the inventory diff and generated attribution file before committing.
Review additions against the [ASF licensing guidelines](https://www.apache.org/legal/resolved.html),
including upstream NOTICE obligations and individual icon family terms.
Check embedded images, fonts, CSS and other inline assets manually. Verify
provenance and add required attributions for new static assets before approving
their hashes. Unknown package licenses and missing texts require an explicit
decision in the checker. Updating the snapshot alone does not approve a license.
