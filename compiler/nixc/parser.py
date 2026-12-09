# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Recursive-descent / Pratt parser for NIX (language editions 2612c and 2612d)."""
from .ast import Node
from .errors import NixError

# operator text -> (binding power, C-style operator name used internally)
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
ASSIGN_OPS = ("=", "+=", "-=", "*=", "/=", "%=")
BLOCK_END = ("end", "elif", "else", "when")
LOOP_KW = ("while", "for", "loop")


def node_to_type(node):
    """Reinterpret an expression node as a syntactic type (generic arguments)."""
    k = node.kind
    if k == "typeexpr":
        return node.tsyn
    names = []
    n = node
    while n.kind == "member":
        names.append(n.name)
        n = n.e
    if n.kind == "ident":
        return ("name", [n.name] + names[::-1])
    if k == "index" and getattr(node, "targs", None):
        base = node_to_type(node.e)
        if base[0] == "name":
            return ("gen", base[1], [node_to_type(a) for a in node.targs])
    raise NixError("expected a type", node.line)


class Parser:
    def __init__(self, tokens, filename="<input>", edition="2612e"):
        self.toks = tokens
        self.i = 0
        self.fn = filename
        self.edition = edition
        self.depth = 0  # >0 inside () [] {}: expressions may span lines

    # ---- token helpers -------------------------------------------------
    @property
    def tok(self):
        return self.toks[self.i]

    def err(self, msg, tok=None):
        raise NixError(msg, (tok or self.tok).line, self.fn)

    def need_edition(self, what, tok=None, since="2612d"):
        if self.edition < since:
            self.err(f"{what} requires language edition {since}", tok)

    def at(self, text):
        t = self.tok
        return t.kind in ("kw", "op") and t.text == text

    def peek(self, n=1):
        return self.toks[min(self.i + n, len(self.toks) - 1)]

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
        while self.at(".") and self.peek().kind == "ident":
            self.advance()
            names.append(self.ident())
        return names

    def at_block_end(self):
        return self.tok.kind == "eof" or any(self.at(k) for k in BLOCK_END)

    def tparams(self):
        """Optional generic parameter list `[T, U]` after a declaration name."""
        names = []
        if self.at("["):
            self.need_edition("generic declarations")
            self.advance()
            while not self.at("]"):
                names.append(self.ident())
                if not self.accept(","):
                    break
            self.expect("]")
            if not names:
                self.err("expected a type parameter name")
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
            path = self.dotted()
            alias = None
            if self.tok.kind == "ident" and self.tok.text == "as" and self.tok.line == t.line:
                self.need_edition("'use ... as'")
                self.advance()
                alias = self.ident()
            return Node("use", t.line, path=path, alias=alias)
        pub = bool(self.accept("pub"))
        t = self.tok
        if self.accept("proc"):
            p = self.signature(t.line)
            self.expect("is")
            p.body = self.block()
            self.expect("end")
            p.pub = pub
            return p
        if self.accept("type"):
            node = self.type_decl(t.line)
            node.pub = pub
            return node
        if self.accept("const"):
            name = self.ident()
            self.expect(":")
            ty = self.type()
            self.expect("=")
            return Node("const", t.line, name=name, tsyn=ty, init=self.expr(), pub=pub)
        if self.accept("var"):
            name = self.ident()
            self.expect(":")
            ty = self.type()
            init = self.expr() if self.accept("=") else None
            return Node("gvar", t.line, name=name, tsyn=ty, init=init, pub=pub)
        self.err(f"unexpected '{t.text or 'end of file'}' at top level")

    def type_decl(self, line):
        name = self.ident()
        tparams = self.tparams()
        self.expect("=")
        union = self.at("union")
        if union:
            self.need_edition("'union'")
        if self.accept("struct") or self.accept("union"):
            fields = []
            while not self.at("end"):
                fname = self.ident()
                self.expect(":")
                fields.append((fname, self.type()))
                self.accept(",")
            self.expect("end")
            return Node("struct", line, name=name, fields=fields, union=union, tparams=tparams)
        if tparams:
            self.err("only structs and unions can be generic", self.toks[self.i - 1])
        if self.accept("enum"):
            base = None
            if self.accept("("):
                base = self.type()
                self.expect(")")
            members = []
            while not self.at("end"):
                mname = self.ident()
                val = self.expr() if self.accept("=") else None
                members.append((mname, val))
                self.accept(",")
            self.expect("end")
            return Node("enum", line, name=name, base=base, members=members, tparams=[])
        return Node("alias", line, name=name, tsyn=self.type(), tparams=[])

    def signature(self, line):
        name = self.ident()
        tparams = self.tparams()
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
        return Node("proc", line, name=name, params=params, ret=ret, body=None, pub=False,
                    tparams=tparams)

    def type(self):
        if self.accept("^"):
            return ("ptr", self.type())
        if self.at("["):
            if self.peek().kind == "op" and self.peek().text == "]":
                self.need_edition("slice types")
                self.advance()
                self.advance()
                return ("slice", self.type())
            self.advance()
            self.depth += 1
            n = self.expr()
            self.depth -= 1
            self.expect("]")
            return ("arr", n, self.type())
        if self.accept("proc"):
            self.expect("(")
            params = []
            while not self.at(")"):
                params.append(self.type())
                if not self.accept(","):
                    break
            self.expect(")")
            ret = self.type() if self.accept("->") else ("name", ["void"])
            return ("fn", params, ret)
        names = self.dotted()
        if self.at("[") and self.tok.line == self.toks[self.i - 1].line:
            self.need_edition("generic types")
            self.advance()
            self.depth += 1
            args = []
            while not self.at("]"):
                args.append(self.type())
                if not self.accept(","):
                    break
            self.depth -= 1
            self.expect("]")
            return ("gen", names, args)
        return ("name", names)

    # ---- statements ----------------------------------------------------
    def block(self):
        stmts = []
        while not self.at_block_end():
            stmts.append(self.stmt())
        return stmts

    def stmt(self):
        t = self.tok
        line = t.line
        if (t.kind == "ident" and self.peek().kind == "op" and self.peek().text == ":"
                and self.peek(2).kind == "kw" and self.peek(2).text in LOOP_KW):
            self.need_edition("loop labels")
            self.advance()
            self.advance()
            loop = self.stmt()
            loop.label = t.text
            return loop
        if self.at("var") or self.at("val") or self.at("const"):
            if self.at("const"):
                self.need_edition("local 'const'", since="2612e")
            self.advance()
            name, ty, init = self.ident(), None, None
            if self.accept(":"):
                ty = self.type()
            if self.accept("="):
                init = self.expr()
            if ty is None and init is None:
                self.err(f"'{name}' needs a type or an initializer", t)
            if t.text in ("val", "const") and init is None:
                self.err(f"'{t.text} {name}' needs an initializer", t)
            return Node("decl", line, name=name, tsyn=ty, init=init,
                        const=(t.text in ("val", "const")), constexpr=(t.text == "const"))
        if self.accept("static"):
            self.expect("var")
            name = self.ident()
            self.expect(":")
            ty = self.type()
            init = self.expr() if self.accept("=") else None
            return Node("static", line, name=name, tsyn=ty, init=init)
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
            return Node("while", line, cond=cond, body=body, label=None)
        if self.accept("loop"):
            body = self.block()
            self.expect("end")
            return Node("loop", line, body=body, label=None)
        if self.accept("for"):
            return self.for_stmt(line)
        if self.accept("match"):
            subject = self.expr()
            self.expect("do")
            cases, els = [], None
            while self.accept("when"):
                vals = [self.when_value()]
                while self.accept(","):
                    vals.append(self.when_value())
                self.expect("then")
                cases.append((vals, self.block()))
            if self.accept("else"):
                els = self.block()
            self.expect("end")
            return Node("match", line, subject=subject, cases=cases, els=els)
        if self.accept("region"):
            name = self.ident()
            self.expect("do")
            body = self.block()
            self.expect("end")
            return Node("region", line, name=name, body=body)
        if self.accept("defer"):
            if self.accept("do"):
                body = self.block()
                self.expect("end")
            else:
                body = [self.stmt()]
            return Node("defer", line, body=body)
        if self.accept("return"):
            val = None
            if self.tok.line == line and not self.at_block_end():
                val = self.expr()
            return Node("return", line, e=val)
        if self.at("break") or self.at("continue"):
            kw = self.advance().text
            label = None
            if self.tok.kind == "ident" and self.tok.line == line:
                self.need_edition("loop labels")
                label = self.advance().text
            return Node(kw, line, label=label)
        e = self.expr()
        for op in ASSIGN_OPS:
            if self.at(op):
                if op == "%=":
                    self.need_edition("'%='", since="2612e")
                self.advance()
                return Node("assign", line, op=op, lhs=e, rhs=self.expr())
        return Node("expr", line, e=e)

    def when_value(self):
        v = self.expr()
        if self.at("..="):
            self.need_edition("range patterns")
            self.advance()
            return ("range", v, self.expr())
        return v

    def for_stmt(self, line):
        var = self.ident()
        idx = None
        if self.at(","):
            self.need_edition("'for i, x in ...'")
            self.advance()
            idx, var = var, self.ident()
        self.expect("in")
        lo = self.expr()
        if self.at("..") or self.at("..="):
            if idx is not None:
                self.err("'for i, x in' iterates over an array or slice, not a range")
            incl = self.advance().text == "..="
            if incl:
                self.need_edition("inclusive ranges")
            hi = self.expr()
            self.expect("do")
            body = self.block()
            self.expect("end")
            return Node("for", line, var=var, lo=lo, hi=hi, body=body, incl=incl, label=None)
        self.need_edition("'for x in <array or slice>'")
        self.expect("do")
        body = self.block()
        self.expect("end")
        return Node("foreach", line, var=var, idx=idx, e=lo, body=body, label=None)

    # ---- expressions ---------------------------------------------------
    def _continues(self, tok):
        """An operator may continue the expression only on the same line,
        unless we are inside brackets."""
        return self.depth > 0 or tok.line == self.toks[self.i - 1].line

    def _is_path(self, node):
        if node.kind == "index" and getattr(node, "targs", None):
            return self._is_path(node.e)
        while node.kind == "member":
            node = node.e
        return node.kind == "ident"

    def type_or_expr(self):
        if self.at("^") or self.at("proc") or (self.at("[") and self.peek().text == "]"):
            return Node("typeexpr", self.tok.line, tsyn=self.type())
        return self.expr()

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
                left = self.index_or_slice(left, t)
            elif t.text == "." and self.peek().kind == "ident":
                self.advance()
                left = Node("member", t.line, e=left, name=self.ident())
            elif t.text == "^":
                self.advance()
                left = Node("deref", t.line, e=left)
            elif t.text == "{" and self._is_path(left):
                left = self.struct_literal(left)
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

    def index_or_slice(self, base, t):
        self.advance()
        self.depth += 1
        lo = None
        if not (self.at("..") or self.at("..=")):
            lo = self.type_or_expr()
        if self.at("..") or self.at("..="):
            self.need_edition("slicing")
            incl = self.advance().text == "..="
            hi = None if self.at("]") else self.expr()
            self.depth -= 1
            self.expect("]")
            return Node("slice", t.line, e=base, lo=lo, hi=hi, incl=incl)
        targs = [lo]
        while self.accept(","):
            targs.append(self.type_or_expr())
        self.depth -= 1
        self.expect("]")
        return Node("index", t.line, e=base, idx=lo, targs=targs)

    def struct_literal(self, path_node):
        tsyn = node_to_type(path_node)
        line = self.advance().line            # '{'
        self.depth += 1
        fields = []
        while not self.at("}"):
            fname = self.ident()
            self.expect(":")
            fields.append((fname, self.expr()))
            if not self.accept(","):
                break
        self.depth -= 1
        self.expect("}")
        return Node("slit", line, tsyn=tsyn, fields=fields)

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
        if k == "kw" and t.text in ("true", "false", "nil"):
            return Node("lit", t.line, text=t.text)
        if k in ("op", "kw"):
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
            if t.text in ("sizeof", "alignof"):
                self.expect("(")
                self.depth += 1
                ty = self.type()
                self.depth -= 1
                self.expect(")")
                return Node("sizeof", t.line, tsyn=ty, align=(t.text == "alignof"))
            if t.text == "if":
                cond = self.expr()
                self.expect("then")
                arms = [(cond, self.expr())]
                while self.accept("elif"):
                    c = self.expr()
                    self.expect("then")
                    arms.append((c, self.expr()))
                self.expect("else")
                els = self.expr()
                self.expect("end")
                return Node("ifx", t.line, arms=arms, els=els)
            if t.text in ("^", "proc"):
                self.i -= 1
                return Node("typeexpr", t.line, tsyn=self.type())
            if t.text == "[":
                self.i -= 1
                ty = self.type()
                if not self.at("{"):
                    return Node("typeexpr", t.line, tsyn=ty)
                if ty[0] != "arr":
                    self.err("array literals need a length like [3]i32 { ... }", t)
                self.advance()
                self.depth += 1
                elems = []
                while not self.at("}"):
                    elems.append(self.expr())
                    if not self.accept(","):
                        break
                self.depth -= 1
                self.expect("}")
                return Node("alit", t.line, tsyn=ty, elems=elems)
        self.err(f"unexpected '{t.text or 'end of file'}' in expression", t)
