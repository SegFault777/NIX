# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Recursive-descent / Pratt parser for NIX."""
from .ast import Node
from .errors import NixError

# operator text -> (binding power, C operator)
BINOPS = {
    "or": (1, "||"), "and": (2, "&&"),
    "==": (4, "=="), "!=": (4, "!="), "<": (4, "<"), "<=": (4, "<="),
    ">": (4, ">"), ">=": (4, ">="),
    "bor": (5, "|"), "bxor": (6, "^"), "band": (7, "&"),
    "shl": (8, "<<"), "shr": (8, ">>"),
    "+": (9, "+"), "-": (9, "-"),
    "*": (10, "*"), "/": (10, "/"), "%": (10, "%"),
}
UNARY_BP = 11
ASSIGN_OPS = ("=", "+=", "-=", "*=", "/=")
BLOCK_END = ("end", "elif", "else")


class Parser:
    def __init__(self, tokens, filename="<input>"):
        self.toks = tokens
        self.i = 0
        self.fn = filename
        self.depth = 0  # >0 inside () or []: expressions may span lines

    # ---- token helpers -------------------------------------------------
    @property
    def tok(self):
        return self.toks[self.i]

    def err(self, msg, tok=None):
        raise NixError(msg, (tok or self.tok).line, self.fn)

    def at(self, text):
        t = self.tok
        return t.kind in ("kw", "op") and t.text == text

    def advance(self):
        t = self.tok
        if t.kind != "eof":
            self.i += 1
        return t

    def accept(self, text):
        return self.advance() if self.at(text) else None

    def expect(self, text):
        if not self.at(text):
            found = self.tok.text or "end of file"
            self.err(f"expected '{text}', found '{found}'")
        return self.advance()

    def ident(self):
        if self.tok.kind != "ident":
            self.err(f"expected identifier, found '{self.tok.text or 'end of file'}'")
        return self.advance().text

    def dotted(self):
        names = [self.ident()]
        while self.at(".") and self.toks[self.i + 1].kind == "ident":
            self.advance()
            names.append(self.ident())
        return names

    # ---- top level -----------------------------------------------------
    def parse_program(self):
        items = []
        while self.tok.kind != "eof":
            items.append(self.item())
        return items

    def item(self):
        t = self.tok
        if self.accept("module"):
            return Node("module", t.line, path=self.dotted())
        if self.accept("use"):
            return Node("use", t.line, path=self.dotted())
        if self.accept("var"):
            name = self.ident()
            self.expect(":")
            return Node("gvar", t.line, name=name, tsyn=self.type())
        if self.accept("proc"):
            p = self.signature(t.line)
            self.expect("is")
            p.body = self.block()
            self.expect("end")
            return p
        if self.accept("type"):
            name = self.ident()
            self.expect("=")
            self.expect("struct")
            fields = []
            while not self.at("end"):
                fname = self.ident()
                self.expect(":")
                fields.append((fname, self.type()))
                self.accept(",")
            self.expect("end")
            return Node("struct", t.line, name=name, fields=fields)
        if self.accept("const"):
            name = self.ident()
            self.expect(":")
            ty = self.type()
            self.expect("=")
            return Node("const", t.line, name=name, tsyn=ty, init=self.expr())
        self.err(f"unexpected '{t.text}' at top level")

    def signature(self, line):
        name = self.ident()
        self.expect("(")
        params = []
        while not self.at(")"):
            pname = self.ident()
            self.expect(":")
            params.append((pname, self.type()))
            if not self.accept(","):
                break
        self.expect(")")
        ret = self.type() if self.accept("->") else ("name", ["void"])
        return Node("proc", line, name=name, params=params, ret=ret, body=None)

    def type(self):
        if self.accept("^"):
            return ("ptr", self.type())
        if self.accept("["):
            self.depth += 1
            n = self.expr()
            self.depth -= 1
            self.expect("]")
            return ("arr", n, self.type())
        return ("name", self.dotted())

    # ---- statements ----------------------------------------------------
    def block(self):
        stmts = []
        while self.tok.kind != "eof" and not any(self.at(k) for k in BLOCK_END):
            stmts.append(self.stmt())
        return stmts

    def stmt(self):
        t = self.tok
        line = t.line
        if self.at("var") or self.at("val"):
            self.advance()
            name, ty, init = self.ident(), None, None
            if self.accept(":"):
                ty = self.type()
            if self.accept("="):
                init = self.expr()
            if ty is None and init is None:
                self.err(f"'{name}' needs a type or an initializer", t)
            if t.text == "val" and init is None:
                self.err(f"'val {name}' needs an initializer", t)
            return Node("decl", line, name=name, tsyn=ty, init=init,
                        const=(t.text == "val"))
        if self.accept("if"):
            cond = self.expr()
            self.expect("then")
            arms, els = [(cond, self.block())], None
            while self.accept("elif"):
                c = self.expr()
                self.expect("then")
                arms.append((c, self.block()))
            if self.accept("else"):
                els = self.block()
            self.expect("end")
            return Node("if", line, arms=arms, els=els)
        if self.accept("while"):
            cond = self.expr()
            self.expect("do")
            body = self.block()
            self.expect("end")
            return Node("while", line, cond=cond, body=body)
        if self.accept("for"):
            var = self.ident()
            self.expect("in")
            lo = self.expr()
            self.expect("..")
            hi = self.expr()
            self.expect("do")
            body = self.block()
            self.expect("end")
            return Node("for", line, var=var, lo=lo, hi=hi, body=body)
        if self.accept("region"):
            name = self.ident()
            self.expect("do")
            body = self.block()
            self.expect("end")
            return Node("region", line, name=name, body=body)
        if self.accept("return"):
            val = None
            if (self.tok.line == line and self.tok.kind != "eof"
                    and not any(self.at(k) for k in BLOCK_END)):
                val = self.expr()
            return Node("return", line, e=val)
        if self.accept("break"):
            return Node("break", line)
        if self.accept("continue"):
            return Node("continue", line)
        e = self.expr()
        for op in ASSIGN_OPS:
            if self.at(op):
                self.advance()
                return Node("assign", line, op=op, lhs=e, rhs=self.expr())
        return Node("expr", line, e=e)

    # ---- expressions ---------------------------------------------------
    def _continues(self, tok):
        """An operator may continue the expression only on the same line,
        unless we are inside brackets."""
        return self.depth > 0 or tok.line == self.toks[self.i - 1].line

    def expr(self, minbp=0):
        left = self.prefix()
        while True:
            t = self.tok
            if t.kind not in ("kw", "op") or not self._continues(t):
                break
            if t.text == "(":
                self.advance()
                self.depth += 1
                args = []
                while not self.at(")"):
                    args.append(self.expr())
                    if not self.accept(","):
                        break
                self.depth -= 1
                self.expect(")")
                left = Node("call", t.line, fn=left, args=args)
            elif t.text == "[":
                self.advance()
                self.depth += 1
                idx = self.expr()
                self.depth -= 1
                self.expect("]")
                left = Node("index", t.line, e=left, idx=idx)
            elif t.text == ".":
                self.advance()
                left = Node("member", t.line, e=left, name=self.ident())
            elif t.text == "^":
                self.advance()
                left = Node("deref", t.line, e=left)
            elif t.text in BINOPS:
                bp, cop = BINOPS[t.text]
                if bp <= minbp:
                    break
                self.advance()
                right = self.expr(bp)
                left = Node("bin", t.line, op=cop, l=left, r=right)
            else:
                break
        return left

    def prefix(self):
        t = self.advance()
        k = t.kind
        if k == "int":
            return Node("int", t.line, text=t.text)
        if k == "float":
            return Node("float", t.line, text=t.text)
        if k == "str":
            return Node("str", t.line, text=t.text)
        if k == "char":
            return Node("char", t.line, text=t.text)
        if k == "ident":
            return Node("ident", t.line, name=t.text)
        if t.text in ("true", "false", "nil") and k == "kw":
            return Node("lit", t.line, text=t.text)
        if k == "op" or k == "kw":
            if t.text == "(":
                self.depth += 1
                e = self.expr()
                self.depth -= 1
                self.expect(")")
                return e
            if t.text == "-":
                return Node("un", t.line, op="-", e=self.expr(UNARY_BP))
            if t.text == "not":
                return Node("un", t.line, op="!", e=self.expr(3))
            if t.text == "bnot":
                return Node("un", t.line, op="~", e=self.expr(UNARY_BP))
            if t.text == "@":
                return Node("addr", t.line, e=self.expr(UNARY_BP))
            if t.text == "cast":
                self.expect("(")
                self.depth += 1
                ty = self.type()
                self.expect(",")
                e = self.expr()
                self.depth -= 1
                self.expect(")")
                return Node("cast", t.line, tsyn=ty, e=e)
            if t.text == "sizeof":
                self.expect("(")
                ty = self.type()
                self.expect(")")
                return Node("sizeof", t.line, tsyn=ty)
        self.err(f"unexpected '{t.text or 'end of file'}' in expression", t)
