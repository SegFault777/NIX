# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Analysis engine of the NIX language server.

`analyze(path, overlay, ...)` loads a file (and everything it imports) using
the real compiler front end, but in a tolerant mode: the parser recovers from
syntax errors and the type checker continues after an error, so features keep
working while the user is typing.  The result is an `Analysis` object with
diagnostics and a position index (definitions, references, types).
"""
import copy
import re
from pathlib import Path

from nixc import types as T
from nixc.ast import Node
from nixc.driver import nix_home
from nixc.errors import NixError
from nixc.lexer import tokenize, Token, Pos, KEYWORDS, KEYWORDS_2612D, RESERVED
from nixc.loader import Loader
from nixc.parser import Parser
from nixc.sema import Sema
from nixc.version import EDITION

from .scopes import ScopeInfo

ITEM_START = {"module", "use", "pub", "proc", "type", "const", "var"}
TOP_START = {"proc", "type", "pub", "module", "use"}
ALL_KEYWORDS = set(KEYWORDS) | KEYWORDS_2612D
IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
BUILTIN_DOC = {
    "i8": "8-bit signed integer", "i16": "16-bit signed integer",
    "i32": "32-bit signed integer", "i64": "64-bit signed integer",
    "isize": "pointer-sized signed integer", "u8": "8-bit unsigned integer",
    "u16": "16-bit unsigned integer", "u32": "32-bit unsigned integer",
    "u64": "64-bit unsigned integer", "usize": "pointer-sized unsigned integer",
    "bool": "boolean (`true` / `false`)", "void": "no value",
}


# ---------------------------------------------------------------------------
# tolerant front end
# ---------------------------------------------------------------------------
class RecoveringParser(Parser):
    """Parser that records errors and resynchronises instead of stopping."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.errors = []
        self._item_err = False

    def _record(self, e):
        if not self._item_err:           # later errors in the same item are usually cascades
            self.errors.append(e)
            self._item_err = True

    def _at_item_start(self):
        t = self.tok
        return t.kind == "kw" and t.text in TOP_START and t.line.col == 0

    def parse_program(self):
        items = []
        while self.tok.kind != "eof":
            start = self.i
            self._item_err = False
            try:
                items.append(self.item())
            except NixError as e:
                self._record(e)
                self.depth = 0
                if self.i == start:
                    self.advance()
                while self.tok.kind != "eof" and not (
                        self.tok.kind == "kw" and self.tok.text in ITEM_START
                        and self.tok.line.col == 0):
                    self.advance()
        return items

    def expect(self, text):
        if text == "end" and not self.at("end") and self._at_item_start():
            prev = self.toks[max(self.i - 1, 0)]
            self._record(NixError("expected 'end' to close this block", prev.line, self.fn))
            return self.tok
        return super().expect(text)

    def block(self):
        stmts = []
        while not self.at_block_end() and not self._at_item_start():
            start = self.i
            try:
                stmts.append(self.stmt())
            except NixError as e:
                self._record(e)
                self.depth = 0
                ln = int(e.line) if e.line else int(self.tok.line)
                if self.i == start:
                    self.advance()
                while (self.tok.kind != "eof" and not self.at_block_end()
                       and int(self.tok.line) <= ln):
                    self.advance()
        return stmts


class LspLoader(Loader):
    def __init__(self, *a, overlay=None, **k):
        super().__init__(*a, **k)
        self.overlay = overlay or {}
        self.errors = []                 # NixError
        self.lex_lines = set()           # (file, line) with a lexical error
        self.comments = {}               # filename -> [comment tokens]

    def parse(self, path, edition):
        key = str(path)
        src = self.overlay.get(key)
        if src is None:
            src = self.read(path)
        comments = []
        for _ in range(50):
            try:
                toks = tokenize(src, key, edition, comments=comments)
                break
            except NixError as e:
                self.errors.append(e)
                self.lex_lines.add((key, int(e.line)))
                comments.clear()
                lines = src.split("\n")
                ln, c, end = int(e.line) - 1, e.col or 0, e.end_col or ((e.col or 0) + 1)
                if 0 <= ln < len(lines):
                    lines[ln] = lines[ln][:c] + "_" * max(end - c, 1) + lines[ln][end:]
                src = "\n".join(lines)
        else:
            toks = [Token("eof", "", Pos(1, 0, 0))]
        self.comments[key] = comments
        p = RecoveringParser(toks, key, edition)
        items = p.parse_program()
        self.errors.extend(p.errors)
        return items, toks, src


class LspSema(Sema):
    """Type checker that keeps going after errors and records extra facts."""

    def __init__(self, prog):
        super().__init__(prog)
        self.errors = []
        self.local_info = []             # (file, name, stmt pos, type, inferred)
        self.stmt_stack = []
        self.bad_names = set()
        self.generic_calls = []          # (file, callee Pos, instance symbol)
        self.tparam_insts = []

    def note(self, e):
        msg = str(getattr(e, "message", e))
        for n in self.bad_names:
            if f"'{n}'" in msg:
                return
        self.errors.append(e)

    def _try(self, fn, *a):
        try:
            return fn(*a)
        except NixError as e:
            self.note(e)
        except RecursionError:
            pass

    def run(self):
        mods = self.prog.modules
        for m in mods:
            saved = m.items
            self.mod = m
            for it in saved:
                m.items = [it]
                self._try(super().declare, m)
            m.items = saved
        for m in mods:
            self.mod = m
            for s in list(m.symbols.values()):
                if s.kind == "type":
                    self._try(self.define_type, s)
        for m in mods:
            self.mod = m
            for s in list(m.symbols.values()):
                self._try(self.resolve_symbol, s)
        for m in mods:
            self.mod = m
            for s in list(m.symbols.values()):
                if s.kind == "proc" and hasattr(s, "ptypes"):
                    self._try(self.check_proc, s)
        for _ in range(500):
            if not self.pending:
                break
            self._try(self.check_proc, self.pending.pop(0))

    def check_proc(self, sym):
        self.bad_names = set()
        super().check_proc(sym)

    def stmt(self, s):
        self.stmt_stack.append(s)
        try:
            super().stmt(s)
        except NixError as e:
            self.note(e)
            if s.kind == "decl" and not hasattr(s, "sym"):
                try:
                    self.bad_names.add(s.name)
                    s.sym = self.declare_local(s.name, T.I64, s.line)
                    s.sym.const = False
                except NixError:
                    pass
        finally:
            self.stmt_stack.pop()

    def declare_local(self, name, ty, line):
        sym = super().declare_local(name, ty, line)
        st = self.stmt_stack[-1] if self.stmt_stack else None
        inferred = st is not None and (st.kind in ("for", "foreach")
                                       or (st.kind == "decl" and st.tsyn is None))
        self.local_info.append((self.mod.filename, name, line, ty, inferred))
        return sym

    def generic_call_target(self, e):
        fn = e.fn
        base = fn.e if (fn.kind == "index" and getattr(fn, "targs", None)) else fn
        pos = base.line
        explicit = fn.kind == "index" and bool(getattr(fn, "targs", None))
        inst = super().generic_call_target(e)
        if inst is not None:
            self.generic_calls.append((self.mod.filename, pos, inst, explicit))
        return inst

    def instantiate_proc(self, gsym, args, line):
        inst = super().instantiate_proc(gsym, args, line)
        inst.generic_of = gsym
        return inst


# ---------------------------------------------------------------------------
# results
# ---------------------------------------------------------------------------
class Diagnostic:
    def __init__(self, file, line, col, end, message, severity=1):
        self.file, self.line, self.col, self.end = file, line, col, end
        self.message, self.severity = message, severity


class ModuleIndex:
    """Per-module position index built from tokens + AST + type information."""

    def __init__(self, an, mod):
        self.an, self.mod = an, mod
        self.tokens = mod.tokens or []
        self.src = mod.src or ""
        self.scopes = ScopeInfo(self.tokens)
        self.pos2idx = {(int(t.line), t.line.col): i for i, t in enumerate(self.tokens)}
        self.occ = {}                    # token idx -> (role, key)
        self.nodes = {}                  # (line, col) -> [Node]
        self.local_types = {}            # name token idx -> (type, inferred)
        self.hints = []                  # (token idx, text)
        self.field_defs = {}             # (type name, field) -> token idx
        self.top_defs = {}               # name -> token idx
        self.enum_defs = {}              # (type, member) -> token idx
        self.item_ranges = []            # (item, first tok, last tok)
        self._build()

    # ---- helpers -------------------------------------------------------
    def idx_at(self, pos):
        return self.pos2idx.get((int(pos), getattr(pos, "col", 0)))

    def key_of_decl(self, d):
        t = self.tokens[d.idx]
        return (d.kind, self.mod.filename, int(t.line), t.line.col)

    def _set(self, idx, role, key):
        if idx is not None and idx not in self.occ:
            self.occ[idx] = (role, key)

    def _file(self):
        return self.mod.filename

    # ---- building ------------------------------------------------------
    def _build(self):
        toks = self.tokens
        f = self._file()
        items = self.mod.items
        # item ranges
        starts = []
        for it in items:
            i = self.idx_at(it.line)
            if i is not None:
                starts.append((i, it))
        for n, (i, it) in enumerate(starts):
            j = starts[n + 1][0] - 1 if n + 1 < len(starts) else len(toks) - 1
            # a leading `pub` belongs to the next item
            while j > i and toks[j].kind == "kw" and toks[j].text == "pub":
                j -= 1
            self.item_ranges.append((it, i, j))
        # declarations
        for it, i, j in self.item_ranges:
            k = it.kind
            if k in ("proc", "struct", "enum", "alias", "const", "gvar"):
                ni = i + 1
                if ni < len(toks) and toks[ni].kind == "ident":
                    self.top_defs[it.name] = ni
                    self._set(ni, "def", ("top", f, it.name))
            if k == "struct":
                for q in range(i, j):
                    if toks[q].kind == "ident" and q + 1 <= j and toks[q + 1].text == ":" \
                            and toks[q + 1].kind == "op" and q > i + 1:
                        self.field_defs[(it.name, toks[q].text)] = q
                        self._set(q, "def", ("field", f, it.name, toks[q].text))
            elif k == "enum":
                depth = 0
                last_line = None
                for q in range(i + 2, j + 1):
                    t = toks[q]
                    if t.text in ("(", "[", "{") and t.kind == "op":
                        depth += 1
                    elif t.text in (")", "]", "}") and t.kind == "op":
                        depth -= 1
                    elif t.kind == "ident" and depth == 0 and q > i + 3 - 1:
                        prev = toks[q - 1]
                        if prev.text in (",", "enum", ")") or int(prev.line) < int(t.line):
                            if q + 0 > i + 2 and not (prev.text == "=" and prev.kind == "op"):
                                self.enum_defs[(it.name, t.text)] = q
                                self._set(q, "def", ("enum", f, it.name, t.text))
        # scope declarations
        for d in self.scopes.decls:
            self._set(d.idx, "def", self.key_of_decl(d))
        # generic tparams on items are Decl 'tparam' already
        # AST walk
        for it in items:
            self._walk(it, None)
        for sym in list(self.an.sema.insts.values()):
            node = getattr(sym, "node", None)
            if node is not None and sym.mod is self.mod and getattr(node, "line", None) is not None:
                self._walk(node, None)
        # type info of locals
        for (file, name, line, ty, inferred) in self.an.sema.local_info:
            if file != f:
                continue
            si = self.idx_at(line)
            if si is None:
                continue
            for q in range(si, min(si + 8, len(toks))):
                if toks[q].kind == "ident" and toks[q].text == name:
                    if q not in self.local_types:
                        self.local_types[q] = (ty, inferred)
                    break
        for (file, pos, inst, explicit) in self.an.sema.generic_calls:
            if file != f or explicit:
                continue
            gi = self.idx_at(pos)
            if gi is None:
                continue
            args = ", ".join(T.type_str(a) for a in inst.tmap.values())
            self.hints.append((gi, f"[{args}]", "generic"))
        self._token_pass()

    def _walk(self, n, proc):
        if isinstance(n, Node):
            pos = n.line
            if hasattr(pos, "col"):
                self.nodes.setdefault((int(pos), pos.col), []).append(n)
            k = n.kind
            if k == "member":
                self._member(n)
            elif k == "ident" and getattr(n, "sym", None) is not None:
                self._qualified(n)
            elif k == "slit":
                self._slit(n)
            for key, v in n.__dict__.items():
                if key in ("kind", "line", "ty", "sym", "psyms", "sret_sym", "rty", "tmp", "argtmp",
                           "generic", "ftype", "direct"):
                    continue
                self._walk(v, proc)
        elif isinstance(n, (list, tuple)):
            for x in n:
                self._walk(x, proc)

    def _target_key(self, sym):
        sym = getattr(sym, "generic_of", sym)
        return ("top", sym.mod.filename, sym.name)

    def _qualified(self, n):
        """`mod.name` rewritten by the type checker into an ident at the dot."""
        sym = n.sym
        if sym.kind not in ("const", "global", "proc", "gproc", "type"):
            return
        i = self.idx_at(n.line)
        if i is None:
            return
        t = self.tokens[i]
        if t.kind == "op" and t.text == ".":
            if i + 1 < len(self.tokens) and self.tokens[i + 1].kind == "ident" \
                    and self.tokens[i + 1].text == getattr(sym, "name", ""):
                self._set(i + 1, "ref", self._target_key(sym))

    def _field_owner(self, ty):
        ty = T.rep(ty) if ty is not None else None
        if ty is None or ty.kind != "struct":
            return None
        gen = getattr(ty, "gen", None)
        sym = gen[0] if gen else getattr(ty, "sym", None)
        if sym is None:
            return None
        return sym

    def _member(self, n):
        i = self.idx_at(n.line)
        base_ty = getattr(n.e, "ty", None)
        if i is None or base_ty is None:
            return
        if i + 1 >= len(self.tokens) or self.tokens[i + 1].kind != "ident":
            return
        owner = self._field_owner(base_ty)
        if owner is not None:
            self._set(i + 1, "ref", ("field", owner.mod.filename, owner.name, n.name))

    def _slit(self, n):
        i = self.idx_at(n.line)
        ty = getattr(n, "ty", None)
        owner = self._field_owner(ty)
        if i is None or owner is None:
            return
        depth = 0
        for q in range(i, len(self.tokens)):
            t = self.tokens[q]
            if t.kind == "op" and t.text in ("{", "(", "["):
                depth += 1
            elif t.kind == "op" and t.text in ("}", ")", "]"):
                depth -= 1
                if depth == 0:
                    break
            elif depth == 1 and t.kind == "ident" and q + 1 < len(self.tokens) \
                    and self.tokens[q + 1].text == ":" and self.tokens[q - 1].text in ("{", ","):
                self._set(q, "ref", ("field", owner.mod.filename, owner.name, t.text))

    def _token_pass(self):
        toks = self.tokens
        mod = self.mod
        f = self._file()
        n = len(toks)
        i = 0
        in_use = False
        while i < n:
            t = toks[i]
            if t.kind == "kw" and t.text == "use":
                # use a.b.c [as x]
                j = i + 1
                path = []
                while j < n and toks[j].kind == "ident" and int(toks[j].line) == int(t.line):
                    path.append((j, toks[j].text))
                    if j + 1 < n and toks[j + 1].text == "." and toks[j + 1].kind == "op":
                        j += 2
                    else:
                        j += 1
                        break
                target = mod.aliases.get(tuple(p[1] for p in path)) if path else None
                if target is not None:
                    self._set(path[-1][0], "ref", ("module", target.filename))
                if j + 1 < n and toks[j].text == "as" and toks[j].kind == "ident":
                    self._set(j + 1, "def", ("alias", f, int(toks[j + 1].line), toks[j + 1].line.col))
                    self.alias_def = getattr(self, "alias_def", {})
                    self.alias_def[toks[j + 1].text] = j + 1
                i = max(j + 1, i + 1)
                continue
            if t.kind != "ident" or i in self.occ:
                i += 1
                continue
            prev = toks[i - 1] if i else None
            nxt = toks[i + 1] if i + 1 < n else None
            if prev is not None and prev.kind == "op" and prev.text in (".",):
                i += 1
                continue
            if prev is not None and prev.kind == "kw" and prev.text in ("break", "continue"):
                i += 1
                continue
            name = t.text
            d = self.scopes.resolve(name, i)
            if d is not None and not (nxt is not None and nxt.text == ":" and nxt.kind == "op"
                                      and d.kind != "param"):
                self._set(i, "ref", self.key_of_decl(d))
                i += 1
                continue
            if nxt is not None and nxt.text == ":" and nxt.kind == "op":
                i += 1
                continue
            # dotted chain a.b.c
            chain = [(i, name)]
            j = i
            while j + 2 < n and toks[j + 1].text == "." and toks[j + 1].kind == "op" \
                    and toks[j + 2].kind == "ident":
                chain.append((j + 2, toks[j + 2].text))
                j += 2
            handled = False
            for k in range(len(chain), 0, -1):
                target = mod.aliases.get(tuple(c[1] for c in chain[:k]))
                if target is None:
                    continue
                self._set(chain[k - 1][0], "ref", ("module", target.filename))
                if k < len(chain):
                    sym = target.symbols.get(chain[k][1])
                    if sym is not None:
                        self._set(chain[k][0], "ref", ("top", target.filename, sym.name))
                        self._enum_member(sym, chain, k + 1, target.filename)
                handled = True
                break
            if not handled:
                sym = mod.symbols.get(name)
                if sym is not None:
                    self._set(i, "ref", ("top", f, name))
                    self._enum_member(sym, chain, 1, f)
                elif name in T.BUILTIN or name in ("void", "bool"):
                    self._set(i, "ref", ("builtin", name))
            i += 1

    def _enum_member(self, sym, chain, k, filename):
        if k < len(chain) and sym.kind == "type" and getattr(sym, "tkind", "") == "enum":
            self._set(chain[k][0], "ref", ("enum", filename, sym.name, chain[k][1]))


class Analysis:
    def __init__(self, path, loader, prog, sema, errors):
        self.path = str(path)
        self.loader, self.prog, self.sema = loader, prog, sema
        self.errors = errors             # NixError list (all files)
        self._idx = {}

    def module(self, filename):
        for m in self.prog.modules:
            if m.filename == str(filename):
                return m
        return None

    def index(self, filename):
        m = self.module(filename)
        if m is None or m.tokens is None:
            return None
        ix = self._idx.get(m.filename)
        if ix is None:
            ix = self._idx[m.filename] = ModuleIndex(self, m)
        return ix

    def diagnostics(self):
        """filename -> [Diagnostic]"""
        out = {}
        seen = set()
        for e in self.errors:
            fn = e.filename
            if fn in (None, "<input>", "<implicit>"):
                fn = self.path
            key = (fn, int(e.line or 0), str(e.message))
            if key in seen:
                continue
            if (fn, int(e.line or 0)) in self.loader.lex_lines and "unexpected character" not in str(e.message) \
                    and "reserved" not in str(e.message):
                continue                 # cascade of a lexical error on the same line
            seen.add(key)
            line = max(int(e.line or 1), 1)
            col, end = e.col, e.end_col
            mod = self.module(fn)
            text = None
            if mod is not None and mod.src is not None:
                lines = mod.src.split("\n")
                text = lines[line - 1] if line - 1 < len(lines) else ""
            if col is None or end is None or end <= col:
                col, end = 0, len(text) if text is not None else 1
                if text is not None:
                    col = len(text) - len(text.lstrip())
            m = re.search(r"'([A-Za-z_][A-Za-z0-9_]*)'", str(e.message))
            if m and text is not None:
                at = text.find(m.group(1), col if col < len(text) else 0)
                if at < 0:
                    at = text.find(m.group(1))
                if at >= 0 and (end - col > len(m.group(1)) or end <= col):
                    col, end = at, at + len(m.group(1))
            out.setdefault(fn, []).append(Diagnostic(fn, line, col, max(end, col + 1), str(e.message)))
        return out


def find_project(path):
    """Directory containing nix.toml above `path` (or None)."""
    p = Path(path).resolve().parent
    for d in [p] + list(p.parents):
        if (d / "nix.toml").is_file():
            return d
    return None


def project_settings(path, default_edition=EDITION):
    """(include dirs, packages, package editions, edition) for a source file."""
    root = find_project(path)
    include, packages, pe = [], {}, {}
    edition = default_edition
    if root is not None:
        try:
            from nixpkg import manifest as mf
            m = mf.load(root)
            ed = getattr(getattr(m, "package", None), "edition", None) or getattr(m, "edition", None)
            if ed:
                edition = ed
        except Exception:
            pass
        include.append(root / "src")
        # path dependencies need no registry
        try:
            from nixpkg import manifest as mf
            m = mf.load(root)
            for name, dep in getattr(m, "dependencies", {}).items():
                dp = getattr(dep, "path", None)
                if dp:
                    packages[name] = str((root / dp / "src").resolve())
        except Exception:
            pass
    include.append(Path(path).resolve().parent)
    return include, packages, pe, edition


def analyze(path, overlay=None, home=None, extra_include=(), edition=None):
    path = str(Path(path).resolve())
    include, packages, pe, ed = project_settings(path)
    if edition:
        ed = edition
    if ed not in ("2612c", "2612d", "2612e"):
        ed = EDITION
    loader = LspLoader(home or nix_home(), list(include) + list(extra_include), ed,
                       packages, pe, overlay=overlay)
    errors = []
    try:
        prog = loader.load_entry(path)
    except NixError as e:
        loader.errors.append(e)
        prog = loader.prog
        if prog.entry is None:
            return Analysis(path, loader, prog, LspSema(prog), list(loader.errors))
    sema = LspSema(prog)
    try:
        sema.run()
    except Exception:
        pass
    errors = loader.errors + sema.errors
    return Analysis(path, loader, prog, sema, errors)
