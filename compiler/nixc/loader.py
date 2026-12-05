# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Module loader: finds, parses and registers every module of a program.

`use ix.mem` loads libix/src/mem.nix; `use a.b` loads <dir>/a/b.nix relative
to the importing file (or any -I directory).  Modules may import each other
cyclically.
"""
from pathlib import Path

from .errors import NixError
from .lexer import tokenize
from .parser import Parser


class Module:
    def __init__(self, path, filename, items):
        self.path = path                 # ['ix', 'mem']
        self.name = ".".join(path)
        self.prefix = "_".join(path) + "_"
        self.filename = str(filename)
        self.items = items
        self.symbols = {}                # name -> Symbol (filled by sema)
        self.aliases = {}                # tuple(path) -> Module


class Program:
    def __init__(self):
        self.modules = []                # in load order, entry first
        self.by_name = {}
        self.entry = None


def libix_dir(home):
    return Path(home) / "libix" / "src"


def parse_file(path):
    src = Path(path).read_text(encoding="utf-8")
    return Parser(tokenize(src, str(path)), str(path)).parse_program()


class Loader:
    def __init__(self, home, include_dirs=()):
        self.home = Path(home)
        self.include = [Path(d) for d in include_dirs]
        self.prog = Program()

    def load_entry(self, path):
        path = Path(path)
        items = parse_file(path)
        decl = next((i for i in items if i.kind == "module"), None)
        mpath = decl.path if decl else [path.stem.replace("-", "_")]
        mod = self._register(mpath, path, items)
        self.prog.entry = mod
        self._resolve_uses(mod)
        self.ensure(["ix", "mem"])           # `region` needs the arena API
        return self.prog

    def ensure(self, mpath):
        name = ".".join(mpath)
        if name in self.prog.by_name:
            return self.prog.by_name[name]
        return self._load(mpath, None, 0, "<implicit>")

    def _register(self, mpath, filename, items):
        mod = Module(list(mpath), filename, items)
        if mod.name in self.prog.by_name:
            raise NixError(f"module '{mod.name}' is defined twice", 0, str(filename))
        self.prog.modules.append(mod)
        self.prog.by_name[mod.name] = mod
        return mod

    def _find(self, mpath, importer):
        if mpath[0] == "ix":
            cand = [libix_dir(self.home).joinpath(*mpath[1:]).with_suffix(".nix")]
        else:
            rel = Path(*mpath).with_suffix(".nix")
            cand = [Path(importer).parent / rel] if importer else []
            cand += [d / rel for d in self.include]
        for c in cand:
            if c.is_file():
                return c
        return None

    def _load(self, mpath, importer, line, importer_name):
        name = ".".join(mpath)
        if name in self.prog.by_name:
            return self.prog.by_name[name]
        f = self._find(mpath, importer)
        if f is None:
            raise NixError(f"cannot find module '{name}'", line, importer_name)
        items = parse_file(f)
        mod = self._register(mpath, f, items)
        self._resolve_uses(mod)
        return mod

    def _resolve_uses(self, mod):
        for it in mod.items:
            if it.kind == "use":
                target = self._load(it.path, mod.filename, it.line, mod.filename)
                prev = mod.aliases.get((it.path[-1],))
                if prev is not None and prev is not target:
                    raise NixError(f"'{it.path[-1]}' already names module '{prev.name}'; "
                                   f"the last component of each 'use' path must be unique", it.line,
                                   mod.filename)
                mod.aliases[tuple(it.path)] = target
                mod.aliases[(it.path[-1],)] = target
