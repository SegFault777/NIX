# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Token-based scope analysis.

Works on the token list alone, so it keeps working while the program is
incomplete or does not type-check.  It finds every declaration of a local
variable, parameter, loop variable, region name or type parameter together
with the token range in which the name is visible.
"""

OPENERS = {"if", "while", "for", "loop", "match", "region", "is", "struct", "union", "enum"}


class Decl:
    __slots__ = ("name", "idx", "kind", "end", "stmt")

    def __init__(self, name, idx, kind, stmt=None):
        self.name, self.idx, self.kind, self.stmt = name, idx, kind, stmt
        self.end = None                     # token index where the name goes out of scope


class Frame:
    def __init__(self, kind, idx):
        self.kind, self.idx = kind, idx
        self.pending = []


class ScopeInfo:
    def __init__(self, tokens):
        self.tokens = tokens
        self.decls = []                     # all Decl
        self.by_name = {}                   # name -> [Decl]
        self.procs = []                     # (proc_kw_idx, name_idx, end_idx)
        self.blocks = []                    # (opener_idx, end_idx)
        self._scan()

    # ---- scanning ------------------------------------------------------
    def _is(self, i, text, kind=None):
        t = self.tokens[i] if 0 <= i < len(self.tokens) else None
        return t is not None and t.text == text and (kind is None or t.kind == kind) \
            and t.kind in ("kw", "op")

    def _add(self, d, frame):
        self.decls.append(d)
        self.by_name.setdefault(d.name, []).append(d)
        frame.pending.append(d)

    def _skip_brackets(self, i):
        """tokens[i] is '[' -> index after the matching ']'."""
        depth = 0
        while i < len(self.tokens):
            if self._is(i, "["):
                depth += 1
            elif self._is(i, "]"):
                depth -= 1
                if depth == 0:
                    return i + 1
            i += 1
        return i

    def _scan(self):
        toks = self.tokens
        n = len(toks)
        top = Frame("top", -1)
        stack = [top]
        pend_proc = []                       # params / tparams waiting for the `is`
        pend_type = []                       # tparams waiting for struct/union
        proc_start = None
        i = 0
        while i < n:
            t = toks[i]
            k, x = t.kind, t.text
            if k == "kw" and x == "proc" and len(stack) == 1:
                # proc NAME [tparams] ( p: T, ... )
                if i + 1 < n and toks[i + 1].kind == "ident":
                    name_i = i + 1
                    proc_start = (i, name_i)
                    j = name_i + 1
                    pend_proc = []
                    if self._is(j, "["):
                        e = self._skip_brackets(j)
                        for q in range(j + 1, e - 1):
                            if toks[q].kind == "ident":
                                pend_proc.append(Decl(toks[q].text, q, "tparam"))
                        j = e
                    if self._is(j, "("):
                        depth, q = 0, j
                        expect_name = True
                        while q < n:
                            if self._is(q, "(") or self._is(q, "["):
                                depth += 1
                            elif self._is(q, ")") or self._is(q, "]"):
                                depth -= 1
                                if depth == 0:
                                    break
                            elif depth == 1 and expect_name and toks[q].kind == "ident" \
                                    and self._is(q + 1, ":"):
                                pend_proc.append(Decl(toks[q].text, q, "param"))
                                expect_name = False
                            elif depth == 1 and self._is(q, ","):
                                expect_name = True
                            q += 1
                i += 1
                continue
            if k == "kw" and x == "type" and len(stack) == 1:
                pend_type = []
                if i + 2 < n and toks[i + 1].kind == "ident" and self._is(i + 2, "["):
                    e = self._skip_brackets(i + 2)
                    for q in range(i + 3, e - 1):
                        if toks[q].kind == "ident":
                            pend_type.append(Decl(toks[q].text, q, "tparam"))
                i += 1
                continue
            if k == "kw" and x in OPENERS:
                f = Frame(x, i)
                if x == "is":
                    for d in pend_proc:
                        self.decls.append(d)
                        self.by_name.setdefault(d.name, []).append(d)
                        f.pending.append(d)
                    pend_proc = []
                    f.proc = proc_start
                elif x in ("struct", "union"):
                    for d in pend_type:
                        self.decls.append(d)
                        self.by_name.setdefault(d.name, []).append(d)
                        f.pending.append(d)
                    pend_type = []
                stack.append(f)
                if x == "for":
                    j = i + 1
                    if j < n and toks[j].kind == "ident":
                        self._add(Decl(toks[j].text, j, "local", i), f)
                        if self._is(j + 1, ",") and j + 2 < n and toks[j + 2].kind == "ident":
                            self._add(Decl(toks[j + 2].text, j + 2, "local", i), f)
                elif x == "region":
                    if i + 1 < n and toks[i + 1].kind == "ident":
                        self._add(Decl(toks[i + 1].text, i + 1, "local", i), f)
            elif k == "kw" and x == "do" and i > 0 and self._is(i - 1, "defer"):
                stack.append(Frame("defer", i))
            elif k == "kw" and x in ("var", "val") and len(stack) > 1:
                if i + 1 < n and toks[i + 1].kind == "ident":
                    stmt = i - 1 if self._is(i - 1, "static") else i
                    self._add(Decl(toks[i + 1].text, i + 1, "local", stmt), stack[-1])
            elif k == "kw" and x in ("elif", "else", "when"):
                f = stack[-1]
                for d in f.pending:
                    if d.kind == "local":
                        d.end = i
                f.pending = [d for d in f.pending if d.kind != "local"]
            elif k == "kw" and x == "end" and len(stack) > 1:
                f = stack.pop()
                for d in f.pending:
                    d.end = i
                self.blocks.append((f.idx, i))
                if f.kind == "is" and getattr(f, "proc", None):
                    self.procs.append((f.proc[0], f.proc[1], i))
            i += 1
        for f in stack:                      # unterminated blocks run to the end
            for d in f.pending:
                d.end = n
            if f.kind == "is" and getattr(f, "proc", None):
                self.procs.append((f.proc[0], f.proc[1], n))
        for d in self.decls:
            if d.end is None:
                d.end = n

    # ---- queries -------------------------------------------------------
    def resolve(self, name, idx):
        """The innermost declaration of `name` visible at token `idx`."""
        best = None
        for d in self.by_name.get(name, ()):
            if d.idx < idx < d.end or (d.kind in ("param", "tparam") and d.idx < idx < d.end):
                if best is None or d.idx > best.idx:
                    best = d
        return best

    def visible(self, idx):
        """All declarations visible at token `idx` (innermost wins per name)."""
        seen = {}
        for d in self.decls:
            if d.idx < idx < d.end:
                if d.name not in seen or d.idx > seen[d.name].idx:
                    seen[d.name] = d
        return list(seen.values())

    def enclosing_proc(self, idx):
        for kw, name, end in self.procs:
            if kw <= idx <= end:
                return kw, name, end
        return None
