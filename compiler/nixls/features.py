# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""LSP feature implementations on top of `analysis`."""
import re
from pathlib import Path

from nixc import types as T
from nixc.lexer import KEYWORDS, KEYWORDS_2612D, RESERVED
from nixc.driver import nix_home

from .analysis import ALL_KEYWORDS, BUILTIN_DOC, IDENT_RE
from .workspace import path_to_uri, to_lsp, from_lsp

# LSP numeric kinds
K_FUNCTION, K_FIELD, K_VARIABLE, K_CLASS, K_MODULE = 3, 5, 6, 7, 9
K_ENUM, K_KEYWORD, K_SNIPPET, K_CONSTANT, K_STRUCT, K_ENUMMEMBER, K_TPARAM = 13, 14, 15, 21, 22, 20, 25

SNIPPETS = {
    "proc": "proc ${1:name}(${2}) -> ${3:i32} is\n    $0\nend",
    "if": "if ${1:cond} then\n    $0\nend",
    "ifelse": "if ${1:cond} then\n    $2\nelse\n    $0\nend",
    "while": "while ${1:cond} do\n    $0\nend",
    "for": "for ${1:i} in ${2:0}..${3:n} do\n    $0\nend",
    "foreach": "for ${1:i}, ${2:x} in ${3:items} do\n    $0\nend",
    "match": "match ${1:value} do\n    when ${2:0} then\n        $0\n    else\n    end\nend",
    "struct": "type ${1:Name} = struct\n    ${2:field}: ${3:i32}\nend",
    "enum": "type ${1:Name} = enum\n    ${2:first}\n    ${3:second}\nend",
    "region": "region ${1:arena} do\n    $0\nend",
}


def rng(text_lines, line, col, end):
    t = text_lines[line - 1] if 0 < line <= len(text_lines) else ""
    return {"start": {"line": line - 1, "character": to_lsp(t, col)},
            "end": {"line": line - 1, "character": to_lsp(t, end)}}


class Features:
    def __init__(self, ws):
        self.ws = ws
        self.home = Path(ws.home or nix_home())

    # ---- helpers -------------------------------------------------------
    def _doc(self, path):
        an = self.ws.analysis(path)
        ix = an.index(path)
        return an, ix

    def token_at(self, ix, line0, ch):
        lines = ix.src.split("\n")
        text = lines[line0] if line0 < len(lines) else ""
        col = from_lsp(text, ch)
        best = None
        for i, t in enumerate(ix.tokens):
            if int(t.line) - 1 == line0 and t.line.col <= col <= t.line.end:
                if best is None or (t.line.col <= col < t.line.end):
                    best = i
                    if t.line.col <= col < t.line.end:
                        break
        return best

    def loc(self, an, filename, idx):
        ix = an.index(filename)
        if ix is None:
            return None
        t = ix.tokens[idx]
        lines = ix.src.split("\n")
        return {"uri": path_to_uri(filename),
                "range": rng(lines, int(t.line), t.line.col, t.line.end)}

    def def_index(self, an, key):
        """(filename, token idx) of the definition for a key, searching loaded modules."""
        kind = key[0]
        if kind in ("local", "param", "tparam", "alias"):
            fn = key[1]
            ix = an.index(fn)
            if ix is None:
                return None
            i = ix.pos2idx.get((key[2], key[3]))
            return (fn, i) if i is not None else None
        if kind == "module":
            return (key[1], 0) if an.index(key[1]) is not None and an.index(key[1]).tokens else None
        ix = an.index(key[1])
        if ix is None:
            return None
        if kind == "top":
            i = ix.top_defs.get(key[2])
        elif kind == "field":
            i = ix.field_defs.get((key[2], key[3]))
        elif kind == "enum":
            i = ix.enum_defs.get((key[2], key[3]))
        else:
            return None
        return (key[1], i) if i is not None else None

    # ---- diagnostics ---------------------------------------------------
    def diagnostics(self, path):
        an = self.ws.analysis(path)
        out = {}
        for fn, ds in an.diagnostics().items():
            m = an.module(fn)
            lines = (m.src if m and m.src else "").split("\n")
            out[fn] = [{"range": rng(lines, d.line, d.col, d.end), "severity": d.severity,
                        "source": "nixc", "message": d.message} for d in ds]
        out.setdefault(str(Path(path).resolve()), [])
        return out

    # ---- definition ----------------------------------------------------
    def definition(self, path, line0, ch):
        an, ix = self._doc(path)
        if ix is None:
            return None
        i = self.token_at(ix, line0, ch)
        if i is None or i not in ix.occ:
            return None
        role, key = ix.occ[i]
        if key[0] == "builtin":
            return None
        d = self.def_index(an, key)
        if d is None:
            return None
        return self.loc(an, d[0], d[1])

    # ---- references ----------------------------------------------------
    def find_occurrences(self, path, key, include_decl=True):
        """All (filename, token idx, role) of `key` in the workspace."""
        res = {}
        files = list(self.ws.files())
        files.append(str(Path(path).resolve()))
        for fn in dict.fromkeys(files):
            try:
                an = self.ws.analysis(fn)
            except Exception:
                continue
            ix = an.index(fn)
            if ix is None:
                continue
            for i, (role, k) in ix.occ.items():
                if k == key and (include_decl or role != "def"):
                    res[(fn, i)] = (role, an)
            # keys defined in this file but referenced by other (imported) modules
            for m in an.prog.modules:
                if m.filename == fn:
                    continue
                if not self._in_workspace(m.filename):
                    continue
                mix = an.index(m.filename)
                if mix is None:
                    continue
                for i, (role, k) in mix.occ.items():
                    if k == key and (include_decl or role != "def"):
                        res[(m.filename, i)] = (role, an)
        return res

    def _in_workspace(self, fn):
        fn = str(fn)
        try:
            if Path(fn).resolve().is_relative_to(self.home.resolve() / "libix"):
                return False
        except Exception:
            pass
        return True

    def references(self, path, line0, ch, include_decl=True):
        an, ix = self._doc(path)
        i = self.token_at(ix, line0, ch) if ix else None
        if i is None or i not in ix.occ:
            return []
        key = ix.occ[i][1]
        if key[0] == "builtin":
            return []
        occ = self.find_occurrences(path, key, include_decl)
        out = []
        for (fn, idx), (role, a) in sorted(occ.items()):
            l = self.loc(a, fn, idx)
            if l:
                out.append(l)
        return out

    def highlights(self, path, line0, ch):
        an, ix = self._doc(path)
        i = self.token_at(ix, line0, ch) if ix else None
        if i is None or i not in ix.occ:
            return []
        key = ix.occ[i][1]
        lines = ix.src.split("\n")
        out = []
        for j, (role, k) in sorted(ix.occ.items()):
            if k == key:
                t = ix.tokens[j]
                out.append({"range": rng(lines, int(t.line), t.line.col, t.line.end),
                            "kind": 3 if role == "def" else 2})
        return out

    # ---- rename --------------------------------------------------------
    def prepare_rename(self, path, line0, ch):
        an, ix = self._doc(path)
        i = self.token_at(ix, line0, ch) if ix else None
        if i is None or i not in ix.occ:
            return None
        key = ix.occ[i][1]
        if key[0] in ("builtin", "module"):
            return None
        d = self.def_index(an, key)
        if d is None or not self._in_workspace(d[0]):
            return None
        t = ix.tokens[i]
        lines = ix.src.split("\n")
        return {"range": rng(lines, int(t.line), t.line.col, t.line.end), "placeholder": t.text}

    def rename(self, path, line0, ch, new):
        an, ix = self._doc(path)
        i = self.token_at(ix, line0, ch) if ix else None
        if i is None or i not in ix.occ:
            raise ValueError("nothing to rename here")
        role, key = ix.occ[i]
        if key[0] in ("builtin", "module"):
            raise ValueError("this name cannot be renamed")
        if not IDENT_RE.match(new) or new in ALL_KEYWORDS or new in RESERVED \
                or new in T.BUILTIN or new in ("bool", "void"):
            raise ValueError(f"'{new}' is not a valid name")
        d = self.def_index(an, key)
        if d is None or not self._in_workspace(d[0]):
            raise ValueError("the definition is outside the workspace (standard library)")
        self._check_clash(an, key, d, new)
        occ = self.find_occurrences(path, key, True)
        changes = {}
        for (fn, idx), (r, a) in occ.items():
            aix = a.index(fn)
            t = aix.tokens[idx]
            lines = aix.src.split("\n")
            changes.setdefault(path_to_uri(fn), []).append(
                {"range": rng(lines, int(t.line), t.line.col, t.line.end), "newText": new})
        return {"changes": changes}

    def _check_clash(self, an, key, d, new):
        fn, idx = d
        ix = an.index(fn)
        kind = key[0]
        if kind == "top":
            m = an.module(fn)
            if m is not None and new in m.symbols:
                raise ValueError(f"'{new}' is already defined in this module")
        elif kind == "field":
            if (key[2], new) in ix.field_defs:
                raise ValueError(f"type '{key[2]}' already has a field '{new}'")
        elif kind == "enum":
            if (key[2], new) in ix.enum_defs:
                raise ValueError(f"enum '{key[2]}' already has a member '{new}'")
        elif kind in ("local", "param", "tparam"):
            old = next((x for x in ix.scopes.decls if x.idx == idx), None)
            if old is not None:
                for x in ix.scopes.by_name.get(new, []):
                    if x.idx < old.end and old.idx < x.end:
                        raise ValueError(f"'{new}' is already declared in this scope")
                if kind != "tparam":
                    pr = ix.scopes.enclosing_proc(idx)
                    if pr and new in ix.mod.symbols:
                        pass

    # ---- hover ---------------------------------------------------------
    def _doc_comment(self, an, filename, tok_idx):
        """`--` comment lines directly above the item that starts at token tok_idx."""
        m = an.module(filename)
        ix = an.index(filename)
        if m is None or ix is None:
            return ""
        comments = an.loader.comments.get(filename, [])
        line = int(ix.tokens[tok_idx].line)
        j = tok_idx
        while j > 0 and ix.tokens[j - 1].kind == "kw" and ix.tokens[j - 1].text == "pub" \
                and int(ix.tokens[j - 1].line) == line:
            j -= 1
            line = int(ix.tokens[j].line)
        by_line = {int(c.line): c for c in comments}
        out = []
        ln = line - 1
        while ln in by_line and by_line[ln].line.col == 0:
            out.append(by_line[ln].text[2:].strip())
            ln -= 1
        return "\n".join(reversed(out))

    def _source_slice(self, ix, a, b):
        toks = ix.tokens[a:b + 1]
        if not toks:
            return ""
        lines = ix.src.split("\n")
        first, last = toks[0], toks[-1]
        if int(first.line) == int(last.line):
            return lines[int(first.line) - 1][first.line.col:last.line.end]
        parts = [lines[int(first.line) - 1][first.line.col:]]
        for ln in range(int(first.line), int(last.line) - 1):
            parts.append(lines[ln])
        parts.append(lines[int(last.line) - 1][:last.line.end])
        return "\n".join(parts)

    def _item_of(self, ix, name):
        for it, a, b in ix.item_ranges:
            if getattr(it, "name", None) == name and it.kind in ("proc", "struct", "enum", "alias", "const", "gvar"):
                return it, a, b
        return None

    def _signature_text(self, ix, a, b):
        """Source text of a proc header (up to `is`)."""
        end = a
        for q in range(a, b + 1):
            if ix.tokens[q].kind == "kw" and ix.tokens[q].text == "is":
                end = q - 1
                break
        else:
            end = min(b, a + 40)
        return self._source_slice(ix, a, end)

    def hover_text(self, an, ix, i):
        role, key = ix.occ.get(i, (None, None))
        t = ix.tokens[i]
        parts = []
        code = None
        doc = ""
        kind = key[0] if key else None
        if kind == "builtin":
            code = f"{key[1]}"
            doc = BUILTIN_DOC.get(key[1], "")
            if key[1] in T.BUILTIN:
                ty = T.BUILTIN[key[1]]
                doc += f"  \nsize {ty.size} bytes"
        elif kind == "module":
            m = an.module(key[1])
            code = f"module {m.name}" if m else "module"
            if m:
                doc = f"`{key[1]}`"
        elif kind == "alias":
            code = f"use ... as {t.text}"
        elif kind == "top":
            m = an.module(key[1])
            mix = an.index(key[1])
            sym = m.symbols.get(key[2]) if m else None
            hit = self._item_of(mix, key[2]) if mix else None
            if hit:
                it, a, b = hit
                pub = "pub " if getattr(it, "pub", False) else ""
                if it.kind == "proc":
                    code = pub + self._signature_text(mix, a, b)
                    if sym is not None and getattr(sym, "kind", "") == "gproc":
                        doc = "generic procedure; type arguments are inferred from the call or written `name[T](...)`"
                elif it.kind == "struct":
                    body = self._source_slice(mix, a, b)
                    code = pub + body if body.count("\n") <= 14 else pub + "\n".join(body.split("\n")[:14]) + "\n..."
                    if sym is not None and getattr(sym, "ty", None) is not None and sym.kind == "type":
                        try:
                            doc = f"size {T.size_of(sym.ty)} bytes, align {T.align_of(sym.ty)}"
                        except Exception:
                            pass
                elif it.kind == "enum":
                    body = self._source_slice(mix, a, b)
                    code = pub + body if body.count("\n") <= 14 else pub + "\n".join(body.split("\n")[:14]) + "\n..."
                elif it.kind == "alias":
                    code = pub + self._source_slice(mix, a, b)
                elif it.kind in ("const", "gvar"):
                    code = pub + self._source_slice(mix, a, b)
                    if sym is not None and getattr(sym, "value", None) is not None:
                        doc = f"value: `{sym.value}`"
                if hit:
                    d2 = self._doc_comment(an, key[1], a)
                    doc = (d2 + "\n\n" + doc).strip()
        elif kind in ("local", "param", "tparam"):
            d = self.def_index(an, key)
            if d:
                dix = an.index(d[0])
                di = d[1]
                name = dix.tokens[di].text
                if kind == "tparam":
                    code = f"type parameter {name}"
                    doc = self._instances(an, dix, di)
                elif kind == "param":
                    q = di + 2
                    end = q
                    depth = 0
                    while end < len(dix.tokens):
                        tk = dix.tokens[end]
                        if tk.kind == "op" and tk.text in ("(", "["):
                            depth += 1
                        elif tk.kind == "op" and tk.text in (")", "]"):
                            if depth == 0:
                                break
                            depth -= 1
                        elif tk.kind == "op" and tk.text == "," and depth == 0:
                            break
                        end += 1
                    code = f"(parameter) {name}: {self._source_slice(dix, q, end - 1)}"
                else:
                    info = dix.local_types.get(di)
                    prev = dix.tokens[di - 1]
                    kw = prev.text if prev.kind == "kw" and prev.text in ("var", "val") else "local"
                    if prev.kind == "kw" and prev.text == "region":
                        kw = "region"
                    if info:
                        code = f"({kw}) {name}: {T.type_str(info[0])}"
                        doc = self._type_notes(info[0]) + ("\n\n_inferred_" if info[1] else "")
                    else:
                        code = f"({kw}) {name}"
        elif kind == "field":
            d = self.def_index(an, key)
            if d:
                dix = an.index(d[0])
                di = d[1]
                end = di + 2
                while end < len(dix.tokens) and not (
                        (dix.tokens[end].kind == "ident" and end + 1 < len(dix.tokens)
                         and dix.tokens[end + 1].text == ":") or dix.tokens[end].text == "end"
                        or dix.tokens[end].text == ","):
                    end += 1
                code = f"(field) {key[2]}.{key[3]}: {self._source_slice(dix, di + 2, end - 1)}"
                doc = self._field_extra(an, key)
        elif kind == "enum":
            m = an.module(key[1])
            sym = m.symbols.get(key[2]) if m else None
            val = ""
            if sym is not None and getattr(sym, "ty", None) is not None:
                for n_, v_ in getattr(sym.ty, "members", []):
                    if n_ == key[3]:
                        val = f" = {v_}"
            code = f"(enum member) {key[2]}.{key[3]}{val}"
        # expression information from the type checker
        extra = self._expr_info(an, ix, i)
        if code is None and extra is None:
            return None
        md = ""
        if code:
            md += "```nix\n" + code + "\n```\n"
        if doc:
            md += doc + "\n\n"
        if extra:
            md += extra
        return md.strip()

    def _field_extra(self, an, key):
        m = an.module(key[1])
        sym = m.symbols.get(key[2]) if m else None
        ty = getattr(sym, "ty", None) if sym is not None else None
        if ty is not None and ty.kind == "struct":
            for n_, t_, off in ty.fields:
                if n_ == key[3]:
                    return f"offset {off}, size {T.size_of(t_)} bytes"
        return ""

    def _type_notes(self, ty):
        try:
            r = T.rep(ty)
        except Exception:
            r = ty
        if r.kind == "slice":
            return f"slice of `{T.type_str(r.of)}`: pointer + length (16 bytes)"
        if r.kind == "arr":
            return f"array of {r.n} x `{T.type_str(r.of)}`, {T.size_of(r)} bytes"
        if r.kind == "struct" and getattr(r, "gen", None):
            g, args = r.gen
            return f"generic type `{g.name}` instantiated with " + ", ".join(f"`{T.type_str(a)}`" for a in args)
        return ""

    def _instances(self, an, ix, di):
        """How a generic procedure's type parameter was instantiated in this program."""
        pr = ix.scopes.enclosing_proc(di)
        if pr is None:
            return ""
        name = ix.tokens[pr[1]].text
        tp = ix.tokens[di].text
        seen = []
        for inst in an.sema.insts.values():
            g = getattr(inst, "generic_of", None)
            if g is not None and g.name == name and g.mod is ix.mod and tp in inst.tmap:
                s = f"`{tp} = {T.type_str(inst.tmap[tp])}`"
                if s not in seen:
                    seen.append(s)
        return ("instantiated with: " + ", ".join(seen)) if seen else ""

    def _expr_info(self, an, ix, i):
        t = ix.tokens[i]
        key = (int(t.line), t.line.col)
        lines = []
        for n in ix.nodes.get(key, []):
            ty = getattr(n, "ty", None)
            if ty is None:
                continue
            k = n.kind
            if k in ("typeexpr",):
                continue
            lines.append(f"type: `{T.type_str(ty)}`")
            note = self._type_notes(ty)
            if note:
                lines.append(note)
            break
        for (fn, pos, inst, explicit) in an.sema.generic_calls:
            if fn == ix.mod.filename and (int(pos), pos.col) == key:
                args = ", ".join(f"{k} = {T.type_str(v)}" for k, v in inst.tmap.items())
                lines.append(f"generic call: `{inst.disp}` ({args}) : `{T.type_str(inst.fnty)}`")
                break
        return "  \n".join(lines) if lines else None

    def hover(self, path, line0, ch):
        an, ix = self._doc(path)
        if ix is None:
            return None
        i = self.token_at(ix, line0, ch)
        if i is None:
            return None
        text = self.hover_text(an, ix, i)
        if not text:
            return None
        t = ix.tokens[i]
        lines = ix.src.split("\n")
        return {"contents": {"kind": "markdown", "value": text},
                "range": rng(lines, int(t.line), t.line.col, t.line.end)}

    # ---- symbols -------------------------------------------------------
    def document_symbols(self, path):
        an, ix = self._doc(path)
        if ix is None:
            return []
        lines = ix.src.split("\n")
        kinds = {"proc": 12, "struct": 23, "enum": 10, "alias": 26, "const": 14, "gvar": 13}
        out = []
        for it, a, b in ix.item_ranges:
            if it.kind not in kinds:
                continue
            ni = a + 1
            if ni >= len(ix.tokens):
                continue
            nt, last = ix.tokens[ni], ix.tokens[b]
            sym = {
                "name": it.name, "kind": kinds[it.kind],
                "range": {"start": rng(lines, int(ix.tokens[a].line), ix.tokens[a].line.col, 0)["start"],
                          "end": rng(lines, int(last.line), last.line.col, last.line.end)["end"]},
                "selectionRange": rng(lines, int(nt.line), nt.line.col, nt.line.end),
            }
            kids = []
            if it.kind == "struct":
                for (tn, fn_), q in ix.field_defs.items():
                    if tn == it.name:
                        ft = ix.tokens[q]
                        r = rng(lines, int(ft.line), ft.line.col, ft.line.end)
                        kids.append({"name": fn_, "kind": 8, "range": r, "selectionRange": r})
            elif it.kind == "enum":
                for (tn, mn), q in ix.enum_defs.items():
                    if tn == it.name:
                        ft = ix.tokens[q]
                        r = rng(lines, int(ft.line), ft.line.col, ft.line.end)
                        kids.append({"name": mn, "kind": 22, "range": r, "selectionRange": r})
            if kids:
                sym["children"] = kids
            out.append(sym)
        return out

    def workspace_symbols(self, query):
        out = []
        q = query.lower()
        for fn in self.ws.files():
            if not self._in_workspace(fn):
                continue
            an = self.ws.analysis(fn)
            ix = an.index(fn)
            if ix is None:
                continue
            for name, idx in ix.top_defs.items():
                if q in name.lower():
                    l = self.loc(an, fn, idx)
                    if l:
                        out.append({"name": name, "kind": 12, "location": l})
        return out[:200]

    # ---- inlay hints ---------------------------------------------------
    def inlay_hints(self, path, start0, end0):
        an, ix = self._doc(path)
        if ix is None:
            return []
        lines = ix.src.split("\n")
        out = []
        for idx, (ty, inferred) in ix.local_types.items():
            t = ix.tokens[idx]
            if not inferred or not (start0 <= int(t.line) - 1 <= end0):
                continue
            text = lines[int(t.line) - 1]
            out.append({"position": {"line": int(t.line) - 1, "character": to_lsp(text, t.line.end)},
                        "label": f": {T.type_str(ty)}", "kind": 1, "paddingLeft": False})
        for gi, label, _ in ix.hints:
            t = ix.tokens[gi]
            if not (start0 <= int(t.line) - 1 <= end0):
                continue
            text = lines[int(t.line) - 1]
            out.append({"position": {"line": int(t.line) - 1, "character": to_lsp(text, t.line.end)},
                        "label": label, "kind": 1})
        return out

    # ---- folding -------------------------------------------------------
    def folding(self, path):
        an, ix = self._doc(path)
        if ix is None:
            return []
        out = []
        for a, b in ix.scopes.blocks:
            la, lb = int(ix.tokens[a].line) - 1, int(ix.tokens[b].line) - 1
            if lb > la:
                out.append({"startLine": la, "endLine": lb - 1 if lb - 1 > la else lb, "kind": "region"})
        return out

    # ---- signature help ------------------------------------------------
    def signature_help(self, path, line0, ch):
        an, ix = self._doc(path)
        if ix is None:
            return None
        lines = ix.src.split("\n")
        text = lines[line0] if line0 < len(lines) else ""
        col = from_lsp(text, ch)
        cur = None
        for i, t in enumerate(ix.tokens):
            if (int(t.line) - 1, t.line.end) <= (line0, col):
                cur = i
            else:
                break
        if cur is None:
            return None
        depth, commas, q = 0, 0, cur
        while q >= 0:
            t = ix.tokens[q]
            if t.kind == "op" and t.text in (")", "]", "}"):
                depth += 1
            elif t.kind == "op" and t.text in ("(", "[", "{"):
                if depth == 0:
                    if t.text == "(":
                        break
                    return None
                depth -= 1
            elif t.kind == "op" and t.text == "," and depth == 0:
                commas += 1
            q -= 1
        if q <= 0 or ix.tokens[q - 1].kind != "ident":
            return None
        fi = q - 1
        if fi not in ix.occ or ix.occ[fi][1][0] != "top":
            return None
        key = ix.occ[fi][1]
        m = an.module(key[1])
        mix = an.index(key[1])
        hit = self._item_of(mix, key[2]) if mix else None
        if not hit or hit[0].kind != "proc":
            return None
        it, a, b = hit
        sig = self._signature_text(mix, a, b)
        params = [f"{n}: {self._ptext(mix, a, b, n)}" for n, _ in it.params]
        label = sig
        offs, pos = [], 0
        for p in params:
            at = label.find(p, pos)
            if at >= 0:
                offs.append([at, at + len(p)])
                pos = at + len(p)
            else:
                offs.append(None)
        pinfo = [{"label": o if o else p} for p, o in zip(params, offs)]
        return {"signatures": [{"label": label, "parameters": pinfo,
                                "documentation": self._doc_comment(an, key[1], a)}],
                "activeSignature": 0, "activeParameter": min(commas, max(len(params) - 1, 0))}

    def _ptext(self, mix, a, b, pname):
        for q in range(a, b):
            if mix.tokens[q].kind == "ident" and mix.tokens[q].text == pname and mix.tokens[q + 1].text == ":":
                end, depth = q + 2, 0
                while end <= b:
                    tk = mix.tokens[end]
                    if tk.kind == "op" and tk.text in ("(", "["):
                        depth += 1
                    elif tk.kind == "op" and tk.text in (")", "]"):
                        if depth == 0:
                            break
                        depth -= 1
                    elif tk.kind == "op" and tk.text == "," and depth == 0:
                        break
                    end += 1
                return self._source_slice(mix, q + 2, end - 1)
        return "?"

    # ---- formatting ----------------------------------------------------
    def formatting(self, path):
        from nixfmt.format import format_source
        text = self.ws.text_of(path)
        try:
            new = format_source(text)
        except Exception:
            return []
        if new == text:
            return []
        lines = text.split("\n")
        return [{"range": {"start": {"line": 0, "character": 0},
                           "end": {"line": len(lines), "character": 0}}, "newText": new}]

    # ---- completion ----------------------------------------------------
    def completion(self, path, line0, ch):
        text = self.ws.text_of(path)
        lines = text.split("\n")
        line = lines[line0] if line0 < len(lines) else ""
        col = from_lsp(line, ch)
        j = col
        while j > 0 and (line[j - 1].isalnum() or line[j - 1] == "_"):
            j -= 1
        before = line[:j]
        items = []
        if before.endswith(".") and not before.endswith(".."):
            items = self._member_items(path, text, lines, line0, j, col)
            return {"isIncomplete": False, "items": items}
        m = re.match(r"^\s*use\s+[\w.]*$", before + "x")
        if m and before.strip().startswith("use"):
            return {"isIncomplete": False, "items": self._module_items(path)}
        an, ix = self._doc(path)
        stripped = before.rstrip()
        type_ctx = stripped.endswith((":", "->", "^")) or stripped.endswith("]") and not stripped.endswith("..")
        if ix is None:
            return {"isIncomplete": False, "items": [self._kw(k) for k in sorted(ALL_KEYWORDS)]}
        # token index of the cursor
        cur = len(ix.tokens)
        for i, t in enumerate(ix.tokens):
            if (int(t.line) - 1, t.line.col) >= (line0, j):
                cur = i
                break
        seen = set()

        def add(it):
            if it["label"] not in seen:
                seen.add(it["label"])
                items.append(it)
        for d in ix.scopes.visible(cur):
            if d.kind == "tparam":
                add({"label": d.name, "kind": K_TPARAM, "detail": "type parameter", "sortText": "0" + d.name})
            elif not type_ctx:
                info = ix.local_types.get(d.idx)
                if d.kind == "param":
                    detail = "parameter"
                elif info:
                    detail = T.type_str(info[0])
                else:
                    detail = "local"
                add({"label": d.name, "kind": K_VARIABLE, "detail": detail, "sortText": "0" + d.name})
        for it_, a, b in ix.item_ranges:
            name = getattr(it_, "name", None)
            if not name:
                continue
            k = it_.kind
            if type_ctx and k not in ("struct", "enum", "alias"):
                continue
            kind = {"proc": K_FUNCTION, "struct": K_STRUCT, "enum": K_ENUM, "alias": K_CLASS,
                    "const": K_CONSTANT, "gvar": K_VARIABLE}.get(k)
            if kind is None:
                continue
            detail = self._signature_text(ix, a, b) if k == "proc" else k
            add({"label": name, "kind": kind, "detail": detail, "sortText": "1" + name})
        for key_, target in ix.mod.aliases.items():
            if len(key_) == 1:
                add({"label": key_[0], "kind": K_MODULE, "detail": f"module {target.name}", "sortText": "2" + key_[0]})
        for name in sorted(list(T.BUILTIN) + ["bool", "void"]):
            add({"label": name, "kind": K_CLASS, "detail": BUILTIN_DOC.get(name, "type"), "sortText": "3" + name})
        if not type_ctx:
            for k in sorted(ALL_KEYWORDS):
                add(self._kw(k))
            for name, body in SNIPPETS.items():
                items.append({"label": name, "kind": K_SNIPPET, "insertText": body, "insertTextFormat": 2,
                              "detail": "snippet", "sortText": "9" + name})
        return {"isIncomplete": False, "items": items}

    def _kw(self, k):
        return {"label": k, "kind": K_KEYWORD, "sortText": "8" + k}

    def _module_items(self, path):
        out = []
        for f in sorted((self.home / "libix" / "src").glob("*.nix")):
            out.append({"label": f"ix.{f.stem}", "kind": K_MODULE, "detail": "standard library"})
        from .analysis import find_project
        root = find_project(path)
        base = (root / "src") if root else Path(path).resolve().parent
        cur = Path(path).resolve()
        if base.is_dir():
            for f in sorted(base.rglob("*.nix")):
                if f.resolve() == cur or "target" in f.parts:
                    continue
                rel = f.relative_to(base).with_suffix("")
                out.append({"label": ".".join(rel.parts), "kind": K_MODULE, "detail": "project module"})
        return out

    def _member_items(self, path, text, lines, line0, j, col):
        line = lines[line0]
        patched = line[:j] + "__nix_c" + line[col:]
        new = "\n".join(lines[:line0] + [patched] + lines[line0 + 1:])
        an = self.ws.analysis(path, {str(Path(path).resolve()): new})
        ix = an.index(str(Path(path).resolve()))
        if ix is None:
            return []
        dot = ix.pos2idx.get((line0 + 1, j - 1))
        if dot is None:
            return []
        toks = ix.tokens
        # chain before the dot
        chain = []
        q = dot - 1
        while q >= 0 and toks[q].kind == "ident":
            chain.insert(0, toks[q].text)
            if q - 1 >= 1 and toks[q - 1].kind == "op" and toks[q - 1].text == "." \
                    and toks[q - 2].kind == "ident":
                q -= 2
            else:
                break
        items = []
        mod = ix.mod
        # module alias
        for k in range(len(chain), 0, -1):
            target = mod.aliases.get(tuple(chain[:k]))
            if target is not None and k == len(chain):
                for name, sym in target.symbols.items():
                    if sym.pub or target is mod:
                        items.append(self._sym_item(an, target, sym))
                return items
        # enum type
        if len(chain) == 1 and chain[0] in mod.symbols:
            sym = mod.symbols[chain[0]]
            if sym.kind == "type" and getattr(sym, "tkind", "") == "enum" and getattr(sym, "ty", None):
                for n_, v_ in sym.ty.members:
                    items.append({"label": n_, "kind": K_ENUMMEMBER, "detail": f"{chain[0]}.{n_} = {v_}"})
                return items
        # expression: type from the checker
        for n in ix.nodes.get((line0 + 1, j - 1), []):
            if n.kind == "member" and getattr(n.e, "ty", None) is not None:
                items.extend(self._type_members(n.e.ty, line, j - 1))
                break
        return items

    def _type_members(self, ty, line, dotcol):
        out = []
        r = T.rep(ty)
        extra = None
        if r.kind == "ptr" and T.rep(r.to).kind == "struct":
            # p.field -> p^.field
            extra = [{"range": {"start": {"line": 0, "character": 0}, "end": {"line": 0, "character": 0}},
                      "newText": ""}]
            r = T.rep(r.to)
            ptr_note = " (via ^)"
        else:
            ptr_note = ""
        if r.kind == "struct":
            for n_, t_, off in r.fields:
                out.append({"label": n_, "kind": K_FIELD, "detail": T.type_str(t_) + ptr_note,
                            "documentation": f"offset {off}"})
        elif r.kind == "slice":
            out.append({"label": "ptr", "kind": K_FIELD, "detail": f"^{T.type_str(r.of)}"})
            out.append({"label": "len", "kind": K_FIELD, "detail": "usize"})
        return out

    def _sym_item(self, an, target, sym):
        kind = {"proc": K_FUNCTION, "gproc": K_FUNCTION, "type": K_STRUCT, "gtype": K_STRUCT,
                "const": K_CONSTANT, "global": K_VARIABLE}.get(sym.kind, K_VARIABLE)
        if sym.kind == "type" and getattr(sym, "tkind", "") == "enum":
            kind = K_ENUM
        mix = an.index(target.filename)
        detail = sym.kind
        if mix is not None:
            hit = self._item_of(mix, sym.name)
            if hit and hit[0].kind == "proc":
                detail = self._signature_text(mix, hit[1], hit[2])
        return {"label": sym.name, "kind": kind, "detail": detail}
