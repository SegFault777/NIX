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
from .targets import DEFAULT as DEFAULT_TARGET, target_source
from .version import EDITION


class Module:
    def __init__(self, path, filename, items):
        self.path = path                 # ['ix', 'mem']
        self.name = ".".join(path)
        self.prefix = "_".join(path) + "_"
        self.filename = str(filename)
        self.items = items
        self.edition = EDITION           # language edition this module is compiled with
        self.tokens = None               # token list and source text (kept for language tools)
        self.src = None
        self.symbols = {}                # name -> Symbol (filled by sema)
        self.aliases = {}                # tuple(path) -> Module


class Program:
    def __init__(self):
        self.modules = []                # in load order, entry first
        self.by_name = {}
        self.entry = None
        self.target = DEFAULT_TARGET


VIRTUAL_TARGET = "<ix.target>"


def libix_dir(home):
    return Path(home) / "libix" / "src"


def parse_file(path, edition=EDITION):
    src = Path(path).read_text(encoding="utf-8")
    return Parser(tokenize(src, str(path), edition), str(path), edition).parse_program()


def parse_source(src, path, edition=EDITION):
    """Parse source text; returns (items, tokens).  Language tools override
    `Loader.parse` to use their own text (open editor buffers) and a parser
    that recovers from errors."""
    toks = tokenize(src, str(path), edition)
    return Parser(toks, str(path), edition).parse_program(), toks


class Loader:
    def __init__(self, home, include_dirs=(), edition=EDITION, packages=None,
                 package_editions=None, target=None):
        self.target = target or DEFAULT_TARGET
        self.home = Path(home)
        self.include = [Path(d) for d in include_dirs]
        self.edition = edition
        self.packages = {k: Path(v) for k, v in (packages or {}).items()}
        self.package_editions = package_editions or {}
        self.prog = Program()
        self.prog.target = self.target

    def read(self, path):
        """Source text of a file (`ix.target` is generated for the target)."""
        if str(path) == VIRTUAL_TARGET:
            return target_source(self.target)
        return Path(path).read_text(encoding="utf-8")

    def parse(self, path, edition):
        """Read and parse one file; returns (items, tokens, source text)."""
        src = self.read(path)
        items, toks = parse_source(src, path, edition)
        return items, toks, src

    def load_entry(self, path):
        path = Path(path)
        items, toks, src = self.parse(path, self.edition)
        decl = next((i for i in items if i.kind == "module"), None)
        mpath = decl.path if decl else [path.stem.replace("-", "_")]
        mod = self._register(mpath, path, items)
        mod.tokens, mod.src, mod.edition = toks, src, self.edition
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

    def edition_of(self, mpath):
        """The standard library is always compiled with the newest edition;
        package modules with their package's edition."""
        if mpath[0] == "ix":
            return EDITION
        return self.package_editions.get(mpath[0], self.edition)

    def _find(self, mpath, importer):
        if mpath == ["ix", "target"]:
            return Path(VIRTUAL_TARGET)
        if mpath[0] == "ix":
            rel = Path(*mpath[1:]).with_suffix(".nix")
            cand = [self.home / "libix" / "targets" / self.target.os / rel,   # OS specific override
                    libix_dir(self.home) / rel]
        elif mpath[0] in self.packages:
            root = self.packages[mpath[0]]
            cand = [root.joinpath(*mpath[1:]).with_suffix(".nix") if len(mpath) > 1
                    else root / "lib.nix"]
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
        items, toks, src = self.parse(f, self.edition_of(mpath))
        mod = self._register(mpath, f, items)
        mod.tokens, mod.src, mod.edition = toks, src, self.edition_of(mpath)
        self._resolve_uses(mod)
        return mod

    def _resolve_uses(self, mod):
        for it in mod.items:
            if it.kind == "use":
                target = self._load(it.path, mod.filename, it.line, mod.filename)
                alias = it.alias or it.path[-1]
                prev = mod.aliases.get((alias,))
                if prev is not None and prev is not target:
                    raise NixError(f"'{alias}' already names module '{prev.name}'; "
                                   f"the last component of each 'use' path must be unique "
                                   f"(or rename one with 'use ... as ...')", it.line, mod.filename)
                mod.aliases[tuple(it.path)] = target
                mod.aliases[(alias,)] = target
