// Licensed to the Apache Software Foundation (ASF) under one
// or more contributor license agreements.  See the NOTICE file
// distributed with this work for additional information
// regarding copyright ownership.  The ASF licenses this file
// to you under the Apache License, Version 2.0 (the
// "License"); you may not use this file except in compliance
// with the License.  You may obtain a copy of the License at
//
//   http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing,
// software distributed under the License is distributed on an
// "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
// KIND, either express or implied.  See the License for the
// specific language governing permissions and limitations
// under the License.

const assert = require("node:assert/strict");
const { test } = require("node:test");
const { compileFunction } = require("node:vm");
const { buildSync } = require("esbuild");

const { outputFiles } = buildSync({
  entryPoints: ["src/extension.ts"],
  bundle: true,
  platform: "node",
  packages: "external",
  write: false,
});
const load = compileFunction(outputFiles[0].text, ["module", "require"]);

async function activate(execCommand, { missing, install, failInstall, launchError } = {}) {
  const calls = [];
  const messages = [];
  const commands = [];
  const dependencies = {
    vscode: {
      extensions: { getExtension: () => ({ exports: { settings: { getExecutionDetails: () => ({ execCommand }) } } }) },
      window: {
        showInformationMessage: async (message, action) => {
          messages.push(message);
          return install ? action : undefined;
        },
        showErrorMessage: (message) => messages.push(message),
        createOutputChannel: () => ({ info() {} }),
        onDidChangeActiveTextEditor() {},
        registerWebviewViewProvider() {},
        createTreeView() {},
      },
      commands: { registerCommand() {}, executeCommand: (command) => commands.push(command) },
    },
    child_process: {
      spawnSync(command, args) {
        calls.push([command, ...args]);
        if (launchError) {
          return { error: launchError, status: null };
        }
        return { status: (args.includes("-c") ? missing : failInstall) ? 1 : 0 };
      },
    },
    "vscode-languageclient/node": {
      LanguageClient: class {
        constructor(id, name, server) {
          this.server = server;
        }
        start() {
          calls.push([this.server.command, ...this.server.args]);
        }
        onNotification() {}
        stop() {}
      },
    },
  };
  const extension = {};
  load(extension, (name) => dependencies[name]);
  await extension.exports.activate({ subscriptions: [], asAbsolutePath: () => "" });
  extension.exports.deactivate();
  return { calls, messages, commands };
}

const python = [String.raw`C:\OneDrive - Camden\PyDev v01\.venv\Scripts\python.exe`];

test("discovery and launch preserve the selected executable and arguments", async () => {
  for (const command of [python, ["python"], ["conda", "run", "-n", "my env", "python"]]) {
    const { calls, messages } = await activate(command);
    assert.deepEqual(messages, []);
    assert.deepEqual(calls, [
      [...command, "-c", "import hamilton_lsp"],
      [...command, "-m", "hamilton_lsp"],
    ]);
  }
});

test("a missing server allows dismissal and safe deactivation", async () => {
  const { calls, messages } = await activate(python, { missing: true });
  assert.equal(messages.length, 1);
  assert.equal(calls.length, 1);
});

test("installation uses the selected command and reloads only on success", async () => {
  for (const failInstall of [false, true]) {
    const { calls, commands } = await activate(python, { missing: true, install: true, failInstall });
    assert.deepEqual(calls[1], [...python, "-m", "pip", "install", "apache-hamilton-lsp"]);
    assert.deepEqual(commands, failInstall ? [] : ["workbench.action.reloadWindow"]);
  }
});

test("no interpreter means no probe or pip invocation", async () => {
  const { calls, messages } = await activate(undefined, { install: true });
  assert.deepEqual(calls, []);
  assert.match(messages[0], /interpreter/i);
});

test("a failed interpreter launch never offers installation", async () => {
  const { calls, messages } = await activate(python, { launchError: new Error("ENOENT"), install: true });
  assert.equal(calls.length, 1);
  assert.match(messages[0], /interpreter/i);
});
