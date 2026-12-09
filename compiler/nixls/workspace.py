# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Open documents, workspace files and position conversion."""
import os
import re
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

from .analysis import analyze

SKIP_DIRS = {"target", ".git", "node_modules", "__pycache__", ".nix"}


def uri_to_path(uri):
    u = urlparse(uri)
    p = unquote(u.path)
    if re.match(r"^/[A-Za-z]:", p):          # file:///c:/x on Windows
        p = p[1:]
    return os.path.normpath(p)


def path_to_uri(path):
    p = str(path).replace("\\", "/")
    if re.match(r"^[A-Za-z]:", p):
        p = "/" + p
    return "file://" + quote(p)


def to_lsp(text, col):
    """Python str column -> UTF-16 code unit column."""
    return len(text[:col].encode("utf-16-le")) // 2


def from_lsp(text, ch):
    n = 0
    for i, c in enumerate(text):
        if n >= ch:
            return i
        n += 2 if ord(c) > 0xFFFF else 1
    return len(text)


class Workspace:
    def __init__(self, home=None):
        self.home = home
        self.docs = {}                   # path -> text (open buffers)
        self.versions = {}
        self.roots = []
        self._cache = {}                 # path -> (signature, Analysis)

    # ---- documents -----------------------------------------------------
    def open(self, path, text, version=0):
        self.docs[path] = text
        self.versions[path] = version

    def close(self, path):
        self.docs.pop(path, None)
        self.versions.pop(path, None)

    def apply_change(self, path, change):
        text = self.docs.get(path, "")
        if "range" not in change:
            self.docs[path] = change["text"]
            return
        r = change["range"]
        lines = text.split("\n")

        def offset(p):
            ln = min(p["line"], len(lines) - 1)
            base = sum(len(l) + 1 for l in lines[:ln])
            return base + from_lsp(lines[ln], p["character"])
        a, b = offset(r["start"]), offset(r["end"])
        self.docs[path] = text[:a] + change["text"] + text[b:]

    def text_of(self, path):
        if path in self.docs:
            return self.docs[path]
        try:
            return Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    # ---- analysis ------------------------------------------------------
    def analysis(self, path, overlay_extra=None):
        path = str(Path(path).resolve())
        sig = (tuple(sorted((k, hash(v)) for k, v in self.docs.items())),
               tuple(sorted((k, hash(v)) for k, v in (overlay_extra or {}).items())))
        hit = self._cache.get(path)
        if hit and hit[0] == sig and not overlay_extra:
            return hit[1]
        overlay = dict(self.docs)
        overlay.update(overlay_extra or {})
        an = analyze(path, overlay, self.home)
        if not overlay_extra:
            if len(self._cache) > 64:
                self._cache.clear()
            self._cache[path] = (sig, an)
        return an

    def files(self):
        """All .nix files of the workspace roots plus open documents."""
        out = set(self.docs)
        for root in self.roots:
            n = 0
            for dp, dns, fns in os.walk(root):
                dns[:] = [d for d in dns if d not in SKIP_DIRS]
                for fn in fns:
                    if fn.endswith(".nix"):
                        out.add(os.path.normpath(os.path.join(dp, fn)))
                        n += 1
                if n > 800:
                    break
        return sorted(out)
