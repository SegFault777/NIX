# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Minimal LSP client used by the tests (spawns bin/nixls)."""
import json
import os
import subprocess
import sys
import threading
import queue
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "compiler"))
from nixls.rpc import read_message, write_message  # noqa: E402
from nixls.workspace import path_to_uri  # noqa: E402


class Client:
    def __init__(self, root=None):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        self.p = subprocess.Popen([sys.executable, str(ROOT / "bin" / "nixls")], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        self.n = 0
        self.notes = queue.Queue()
        self.resp = {}
        self.cv = threading.Condition()
        threading.Thread(target=self._read, daemon=True).start()
        self.diag = {}
        r = self.request("initialize", {"processId": None, "rootUri": path_to_uri(root) if root else None,
                                        "capabilities": {}})
        self.caps = r["capabilities"]
        self.notify("initialized", {})

    def _read(self):
        while True:
            m = read_message(self.p.stdout)
            if m is None:
                break
            with self.cv:
                if "id" in m and "method" not in m:
                    self.resp[m["id"]] = m
                else:
                    if m["method"] == "textDocument/publishDiagnostics":
                        self.diag[m["params"]["uri"]] = m["params"]["diagnostics"]
                    self.notes.put(m)
                self.cv.notify_all()

    def notify(self, method, params):
        write_message(self.p.stdin, {"jsonrpc": "2.0", "method": method, "params": params})

    def request(self, method, params, timeout=20):
        self.n += 1
        i = self.n
        write_message(self.p.stdin, {"jsonrpc": "2.0", "id": i, "method": method, "params": params})
        with self.cv:
            if not self.cv.wait_for(lambda: i in self.resp, timeout):
                raise TimeoutError(method)
            m = self.resp.pop(i)
        if "error" in m:
            raise RuntimeError(m["error"]["message"])
        return m["result"]

    def open(self, path, text):
        self.notify("textDocument/didOpen", {"textDocument": {"uri": path_to_uri(path), "languageId": "nix",
                                                              "version": 1, "text": text}})

    def change(self, path, text, version=2):
        self.notify("textDocument/didChange", {"textDocument": {"uri": path_to_uri(path), "version": version},
                                               "contentChanges": [{"text": text}]})

    def wait_diag(self, path, pred=lambda d: True, timeout=10):
        uri = path_to_uri(path)
        with self.cv:
            ok = self.cv.wait_for(lambda: uri in self.diag and pred(self.diag[uri]), timeout)
            if not ok:
                raise TimeoutError(f"no matching diagnostics for {path}: {self.diag.get(uri)}")
            return self.diag[uri]

    def at(self, path, line, ch):
        return {"textDocument": {"uri": path_to_uri(path)}, "position": {"line": line, "character": ch}}

    def close(self):
        try:
            self.request("shutdown", None)
            self.notify("exit", None)
            self.p.wait(5)
        except Exception:
            self.p.kill()
        for f in (self.p.stdin, self.p.stdout, self.p.stderr):
            try:
                f.close()
            except Exception:
                pass
