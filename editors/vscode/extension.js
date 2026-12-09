// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 The NIX Authors
"use strict";
const fs = require("fs");
const path = require("path");
const cp = require("child_process");
const vscode = require("vscode");
const { LanguageClient, TransportKind } = require("vscode-languageclient/node");

let client;
let output;

function config() {
  return vscode.workspace.getConfiguration("nix");
}

/** Directory holding bin/nixls, compiler/ and libix/ */
function nixHome(context) {
  const custom = config().get("home");
  if (custom && fs.existsSync(path.join(custom, "bin", "nixls"))) return custom;
  return path.join(context.extensionPath, "server");
}

function pythonCommand() {
  const p = config().get("pythonPath");
  if (p) return { command: p, args: [] };
  return process.platform === "win32" ? { command: "py", args: ["-3"] } : { command: "python3", args: [] };
}

function startClient(context) {
  const home = nixHome(context);
  const py = pythonCommand();
  const script = path.join(home, "bin", "nixls");
  if (!fs.existsSync(script)) {
    vscode.window.showErrorMessage(`NIX: language server not found at ${script}. Set "nix.home".`);
    return;
  }
  const serverOptions = {
    command: py.command,
    args: [...py.args, script],
    options: { env: { ...process.env, PYTHONDONTWRITEBYTECODE: "1", PYTHONIOENCODING: "utf-8" } },
    transport: TransportKind.stdio,
  };
  const clientOptions = {
    documentSelector: [{ scheme: "file", language: "nixlang" }, { scheme: "untitled", language: "nixlang" }],
    initializationOptions: { home },
    outputChannel: output,
    synchronize: { fileEvents: vscode.workspace.createFileSystemWatcher("**/*.nix") },
  };
  client = new LanguageClient("nix", "NIX Language Server", serverOptions, clientOptions);
  client.start().catch((e) => {
    vscode.window.showErrorMessage(`NIX: cannot start the language server: ${e.message}. Is Python 3 installed?`);
  });
}

async function stopClient() {
  if (client) {
    const c = client;
    client = undefined;
    try { await c.stop(); } catch (_) { /* already stopped */ }
  }
}

function runFile(context) {
  const ed = vscode.window.activeTextEditor;
  if (!ed || ed.document.languageId !== "nixlang") {
    vscode.window.showWarningMessage("NIX: open a .nix file first.");
    return;
  }
  ed.document.save().then(() => {
    const home = nixHome(context);
    const py = pythonCommand();
    const term = vscode.window.createTerminal("NIX");
    const q = (s) => (/\s/.test(s) ? `"${s}"` : s);
    term.show();
    term.sendText([q(py.command), ...py.args, q(path.join(home, "bin", "nixc")), "--run", q(ed.document.fileName)].join(" "));
  });
}

function showVersion(context) {
  const home = nixHome(context);
  const py = pythonCommand();
  cp.execFile(py.command, [...py.args, path.join(home, "bin", "nixc"), "--version"], (err, out) => {
    if (err) vscode.window.showErrorMessage(`NIX: ${err.message}`);
    else vscode.window.showInformationMessage(out.trim());
  });
}

function activate(context) {
  output = vscode.window.createOutputChannel("NIX Language Server");
  context.subscriptions.push(
    output,
    vscode.commands.registerCommand("nix.restartServer", async () => {
      await stopClient();
      startClient(context);
    }),
    vscode.commands.registerCommand("nix.runFile", () => runFile(context)),
    vscode.commands.registerCommand("nix.showVersion", () => showVersion(context)),
    vscode.workspace.onDidChangeConfiguration(async (e) => {
      if (e.affectsConfiguration("nix.pythonPath") || e.affectsConfiguration("nix.home")) {
        await stopClient();
        startClient(context);
      }
    })
  );
  startClient(context);
}

function deactivate() {
  return stopClient();
}

module.exports = { activate, deactivate };
