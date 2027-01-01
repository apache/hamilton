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

import * as vscode from "vscode";
import { spawnSync } from "child_process";
import { DataflowWebviewFeature } from "./features/dataflowWebviewFeature";
import { LSPClientFeature } from "./features/lspClientFeature";
import { SupportLinksFeature } from "./features/supportLinksFeature";

async function installDependenciesMessage(command: string, args: string[]) {
  const install = "Install apache-hamilton[lsp]";
  const selection = await vscode.window.showInformationMessage("Missing the Hamilton language server.", install);
  if (selection !== install) {
    return;
  }

  const result = spawnSync(command, [...args, "-m", "pip", "install", "apache-hamilton-lsp"], { encoding: "utf8" });
  if (result.status !== 0) {
    vscode.window.showErrorMessage(`Could not install the Hamilton language server. ${result.error ?? result.stderr}`);
    return;
  }
  vscode.commands.executeCommand("workbench.action.reloadWindow");
}

let extensionFeatures: vscode.Disposable[] = [];

export async function activate(context: vscode.ExtensionContext) {
  const pythonExtension = vscode.extensions.getExtension("ms-python.python");
  const [command, ...args] = pythonExtension?.exports?.settings?.getExecutionDetails().execCommand ?? [];
  if (!command) {
    vscode.window.showErrorMessage("Select a Python interpreter and reload the window to start Hamilton.");
    return;
  }

  const probe = spawnSync(command, [...args, "-c", "import hamilton_lsp"]);
  if (probe.error || probe.status === null) {
    vscode.window.showErrorMessage("Could not run Python. Select a working interpreter and reload the window.");
    return;
  }
  if (probe.status !== 0) {
    installDependenciesMessage(command, args);
    return;
  }

  extensionFeatures = [
    new LSPClientFeature(context, command, args),
    new DataflowWebviewFeature(context),
    new SupportLinksFeature(),
  ];
}

export function deactivate() {
  extensionFeatures.forEach((feature) => feature.dispose());
}
