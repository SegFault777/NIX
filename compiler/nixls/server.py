# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""The NIX language server: LSP 3.17 over stdio."""
import queue
import sys
import threading
import traceback

from nixc.version import NIX_VERSION

from .features import Features
from .rpc import read_message, write_message
from .workspace import Workspace, path_to_uri, uri_to_path


class Server:
    def __init__(self, inp=None, out=None, home=None):
        self.inp = inp or sys.stdin.buffer
        self.out = out or sys.stdout.buffer
        self.ws = Workspace(home)
        self.feat = Features(self.ws)
        self.q = queue.Queue()
        self.dirty = set()
        self.published = {}              # uri -> last diagnostics
        self.shutdown = False
        self.exit_code = None
        self.lock = threading.Lock()

    # ---- transport -----------------------------------------------------
    def send(self, msg):
        with self.lock:
            write_message(self.out, {"jsonrpc": "2.0", **msg})

    def reply(self, id_, result=None):
        self.send({"id": id_, "result": result})

    def error(self, id_, code, message):
        self.send({"id": id_, "error": {"code": code, "message": message}})

    def notify(self, method, params):
        self.send({"method": method, "params": params})

    def _reader(self):
        try:
            while True:
                m = read_message(self.inp)
                if m is None:
                    break
                self.q.put(m)
        finally:
            self.q.put(None)

    # ---- main loop -----------------------------------------------------
    def serve(self):
        threading.Thread(target=self._reader, daemon=True).start()
        while self.exit_code is None:
            try:
                m = self.q.get(timeout=0.05)
            except queue.Empty:
                self.flush()
                continue
            if m is None:
                self.exit_code = 0 if self.shutdown else 1
                break
            self.handle(m)
            if self.q.empty():
                self.flush()
        return self.exit_code

    def flush(self):
        todo, self.dirty = self.dirty, set()
        for path in sorted(todo):
            self.publish(path)

    def publish(self, path):
        try:
            diags = self.feat.diagnostics(path)
        except Exception:
            traceback.print_exc(file=sys.stderr)
            return
        for fn, ds in diags.items():
            uri = path_to_uri(fn)
            if fn != path and fn not in self.ws.docs and not ds and uri not in self.published:
                continue
            if fn != path and fn not in self.ws.docs and not self._is_user_file(fn):
                continue
            if self.published.get(uri) != ds:
                self.published[uri] = ds
                self.notify("textDocument/publishDiagnostics", {"uri": uri, "diagnostics": ds})

    def _is_user_file(self, fn):
        return self.feat._in_workspace(fn)

    def handle(self, m):
        method = m.get("method")
        id_ = m.get("id")
        params = m.get("params") or {}
        try:
            if method is None:
                return                       # a response to one of our requests
            fn = getattr(self, "on_" + method.replace("/", "_").replace("$", "dollar_"), None)
            if fn is None:
                if id_ is not None:
                    self.error(id_, -32601, f"method not found: {method}")
                return
            result = fn(params)
            if id_ is not None:
                self.reply(id_, result)
        except ValueError as e:
            if id_ is not None:
                self.error(id_, -32602, str(e))
        except Exception as e:
            traceback.print_exc(file=sys.stderr)
            if id_ is not None:
                self.error(id_, -32603, f"internal error: {e}")

    # ---- lifecycle -----------------------------------------------------
    def on_initialize(self, p):
        roots = []
        for f in p.get("workspaceFolders") or []:
            roots.append(uri_to_path(f["uri"]))
        if not roots and p.get("rootUri"):
            roots.append(uri_to_path(p["rootUri"]))
        self.ws.roots = roots
        opts = p.get("initializationOptions") or {}
        if opts.get("home"):
            self.ws.home = opts["home"]
            from pathlib import Path
            self.feat.home = Path(opts["home"])
        return {
            "capabilities": {
                "positionEncoding": "utf-16",
                "textDocumentSync": {"openClose": True, "change": 2, "save": {"includeText": False}},
                "hoverProvider": True,
                "definitionProvider": True,
                "referencesProvider": True,
                "documentHighlightProvider": True,
                "documentSymbolProvider": True,
                "workspaceSymbolProvider": True,
                "renameProvider": {"prepareProvider": True},
                "completionProvider": {"triggerCharacters": ["."], "resolveProvider": False},
                "signatureHelpProvider": {"triggerCharacters": ["(", ","]},
                "inlayHintProvider": True,
                "foldingRangeProvider": True,
                "documentFormattingProvider": True,
            },
            "serverInfo": {"name": "nixls", "version": NIX_VERSION},
        }

    def on_initialized(self, p):
        return None

    def on_shutdown(self, p):
        self.shutdown = True
        return None

    def on_exit(self, p):
        self.exit_code = 0 if self.shutdown else 1

    def on_dollar_cancelRequest(self, p):
        return None

    # ---- documents -----------------------------------------------------
    def on_textDocument_didOpen(self, p):
        d = p["textDocument"]
        path = uri_to_path(d["uri"])
        self.ws.open(path, d["text"], d.get("version", 0))
        self.dirty.add(path)

    def on_textDocument_didChange(self, p):
        path = uri_to_path(p["textDocument"]["uri"])
        for ch in p["contentChanges"]:
            self.ws.apply_change(path, ch)
        self.ws.versions[path] = p["textDocument"].get("version", 0)
        self.dirty.add(path)

    def on_textDocument_didSave(self, p):
        self.dirty.add(uri_to_path(p["textDocument"]["uri"]))

    def on_textDocument_didClose(self, p):
        path = uri_to_path(p["textDocument"]["uri"])
        self.ws.close(path)
        uri = p["textDocument"]["uri"]
        self.published.pop(uri, None)
        self.notify("textDocument/publishDiagnostics", {"uri": uri, "diagnostics": []})

    # ---- requests ------------------------------------------------------
    def _pos(self, p):
        return uri_to_path(p["textDocument"]["uri"]), p["position"]["line"], p["position"]["character"]

    def on_textDocument_hover(self, p):
        return self.feat.hover(*self._pos(p))

    def on_textDocument_definition(self, p):
        return self.feat.definition(*self._pos(p))

    def on_textDocument_references(self, p):
        return self.feat.references(*self._pos(p), include_decl=p.get("context", {}).get("includeDeclaration", True))

    def on_textDocument_documentHighlight(self, p):
        return self.feat.highlights(*self._pos(p))

    def on_textDocument_prepareRename(self, p):
        r = self.feat.prepare_rename(*self._pos(p))
        if r is None:
            raise ValueError("this symbol cannot be renamed")
        return r

    def on_textDocument_rename(self, p):
        return self.feat.rename(*self._pos(p), p["newName"])

    def on_textDocument_completion(self, p):
        return self.feat.completion(*self._pos(p))

    def on_textDocument_signatureHelp(self, p):
        return self.feat.signature_help(*self._pos(p))

    def on_textDocument_documentSymbol(self, p):
        return self.feat.document_symbols(uri_to_path(p["textDocument"]["uri"]))

    def on_workspace_symbol(self, p):
        return self.feat.workspace_symbols(p.get("query", ""))

    def on_textDocument_inlayHint(self, p):
        r = p["range"]
        return self.feat.inlay_hints(uri_to_path(p["textDocument"]["uri"]), r["start"]["line"], r["end"]["line"])

    def on_textDocument_foldingRange(self, p):
        return self.feat.folding(uri_to_path(p["textDocument"]["uri"]))

    def on_textDocument_formatting(self, p):
        return self.feat.formatting(uri_to_path(p["textDocument"]["uri"]))


def main(argv=None):
    s = Server()
    code = s.serve()
    sys.exit(code)
