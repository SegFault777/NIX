# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Semantic analysis: name resolution, type checking, struct layout and
constant folding.  Every expression node gets a `.ty`; every variable
reference gets a `.sym`; every procedure gets its frame size."""
from . import types as T
from .ast import Node
from .errors import NixError
from .parser import BINOPS

COMPARE = {"==", "!=", "<", "<=", ">", ">="}
ESCAPES = {"n": 10, "t": 9, "r": 13, "0": 0, "\\": 92, '"': 34, "'": 39}


class Symbol:
    def __init__(self, kind, name, mod, **kw):
        self.kind, self.name, self.mod = kind, name, mod
        self.__dict__.update(kw)

    @property
    def label(self):
        return self.mod.prefix + self.name


def unescape(body, line, fn):
    """Decode the inside of a string or char literal into bytes."""
    out, i = bytearray(), 0
    while i < len(body):
        c = body[i]
        if c != "\\":
            out += c.encode("utf-8")
            i += 1
            continue
        i += 1
        e = body[i] if i < len(body) else ""
        if e == "x":
            try:
                out.append(int(body[i + 1:i + 3], 16))
            except ValueError:
                raise NixError("bad \\x escape", line, fn)
            i += 3
        elif e in ESCAPES:
            out.append(ESCAPES[e])
            i += 1
        else:
            raise NixError(f"unknown escape '\\{e}'", line, fn)
    return bytes(out)


def dotted_of(node):
    names = []
    while node.kind == "member":
        names.append(node.name)
        node = node.e
    if node.kind != "ident":
        return None
    names.append(node.name)
    return names[::-1]


def wrap(v, ty):
    """Normalise a Python int to the range of an integer type."""
    if ty.kind == "bool":
        return 1 if v else 0
    if ty.kind != "int":
        return v
    bits = ty.size * 8
    v &= (1 << bits) - 1
    return v - (1 << bits) if ty.signed and v >> (bits - 1) else v


class Sema:
    def __init__(self, program):
        self.prog = program
        self.mod = None
        self.scopes = []
        self.frame = 0

    # ---- diagnostics ---------------------------------------------------
    def err(self, msg, line=0):
        raise NixError(msg, line, self.mod.filename if self.mod else "<input>")

    # ---- driver --------------------------------------------------------
    def run(self):
        mods = self.prog.modules
        for m in mods:
            self.declare(m)
        for m in mods:
            self.mod = m
            for s in m.symbols.values():
                if s.kind == "type":
                    self.layout(s)
        for m in mods:
            self.mod = m
            for s in list(m.symbols.values()):
                self.resolve_symbol(s)
        for m in mods:
            self.mod = m
            for s in m.symbols.values():
                if s.kind == "proc":
                    self.check_proc(s)
        self.check_entry()

    def declare(self, m):
        self.mod = m
        for it in m.items:
            k = it.kind
            if k not in ("struct", "const", "gvar", "proc"):
                continue
            if it.name in m.symbols:
                self.err(f"'{it.name}' is already defined", it.line)
            kind = {"struct": "type", "const": "const", "gvar": "global", "proc": "proc"}[k]
            sym = Symbol(kind, it.name, m, node=it)
            if k == "struct":
                sym.ty = T.Struct(f"{m.name}.{it.name}" if m is not self.prog.entry else it.name, sym)
            m.symbols[it.name] = sym

    def resolve_symbol(self, s):
        n = s.node
        if s.kind == "const":
            if getattr(s, "value", None) is not None:
                return
            s.ty = self.resolve_type(self.mod, n.tsyn, n.line)
            if s.ty.kind not in ("int", "bool"):
                self.err("constants must be integers or bool", n.line)
            s.value = None
            s.value = wrap(self.const_eval(self.mod, n.init, s), s.ty)
        elif s.kind == "global":
            s.ty = self.resolve_type(self.mod, n.tsyn, n.line)
            self.ensure_laid(s.ty)
        elif s.kind == "proc":
            s.ptypes = []
            for pn, pt in n.params:
                t = self.resolve_type(self.mod, pt, n.line)
                if T.is_aggregate(t) or t is T.VOID:
                    self.err(f"parameter '{pn}': pass structs and arrays by pointer", n.line)
                s.ptypes.append(t)
            s.rtype = self.resolve_type(self.mod, n.ret, n.line)
            if T.is_aggregate(s.rtype):
                self.err("procedures cannot return structs or arrays; use a pointer", n.line)

    # ---- types ---------------------------------------------------------
    def find_symbol(self, mod, names, line):
        if len(names) == 1:
            return mod.symbols.get(names[0])
        target = mod.aliases.get(tuple(names[:-1]))
        if target is None:
            return None
        return target.symbols.get(names[-1])

    def resolve_type(self, mod, ty, line):
        if ty[0] == "ptr":
            return T.Ptr(self.resolve_type(mod, ty[1], line))
        if ty[0] == "arr":
            n = self.const_eval(mod, ty[1])
            if n < 0:
                self.err("array length must not be negative", line)
            return T.Arr(n, self.resolve_type(mod, ty[2], line))
        names = ty[1]
        if len(names) == 1 and names[0] in T.BUILTIN:
            return T.BUILTIN[names[0]]
        sym = self.find_symbol(mod, names, line)
        if sym is None or sym.kind != "type":
            self.mod = mod
            self.err(f"unknown type '{'.'.join(names)}'", line)
        return sym.ty

    def ensure_laid(self, t):
        if t.kind == "struct":
            self.layout(t.sym)
        elif t.kind == "arr":
            self.ensure_laid(t.of)

    def layout(self, sym):
        st = sym.ty
        if st.laid:
            return
        if st.busy:
            self.err(f"struct '{sym.name}' contains itself", sym.node.line)
        st.busy = True
        saved = self.mod
        self.mod = sym.mod
        off, al, names = 0, 1, set()
        for fname, fsyn in sym.node.fields:
            if fname in names:
                self.err(f"duplicate field '{fname}'", sym.node.line)
            names.add(fname)
            t = self.resolve_type(sym.mod, fsyn, sym.node.line)
            if t is T.VOID:
                self.err("field cannot be void", sym.node.line)
            self.ensure_laid(t)
            a = T.align_of(t)
            off = T.align_up(off, a)
            st.fields.append((fname, t, off))
            off += T.size_of(t)
            al = max(al, a)
        st.size, st.align = T.align_up(off, al), al
        st.laid, st.busy = True, False
        self.mod = saved

    # ---- constants -----------------------------------------------------
    def const_eval(self, mod, e, owner=None):
        k = e.kind
        saved = self.mod
        self.mod = mod
        try:
            if k == "int":
                return int(e.text.replace("_", ""), 0)
            if k == "char":
                return unescape(e.text[1:-1], e.line, mod.filename)[0]
            if k == "lit" and e.text in ("true", "false"):
                return 1 if e.text == "true" else 0
            if k == "un":
                v = self.const_eval(mod, e.e)
                return {"-": -v, "~": ~v, "!": int(not v)}[e.op]
            if k == "bin":
                a, b = self.const_eval(mod, e.l), self.const_eval(mod, e.r)
                return self.fold(e.op, a, b, e.line)
            if k == "sizeof":
                t = self.resolve_type(mod, e.tsyn, e.line)
                self.ensure_laid(t)
                return T.size_of(t)
            if k == "cast":
                t = self.resolve_type(mod, e.tsyn, e.line)
                if t.kind not in ("int", "bool"):
                    self.err("only integer casts are allowed in constants", e.line)
                return wrap(self.const_eval(mod, e.e), t)
            if k in ("ident", "member"):
                names = dotted_of(e)
                sym = self.find_symbol(mod, names, e.line) if names else None
                if sym is not None and sym.kind == "const":
                    if not hasattr(sym, "value"):
                        self.mod = sym.mod
                        self.resolve_symbol(sym)
                        self.mod = mod
                    if sym.value is None:
                        self.err(f"constant '{sym.name}' depends on itself", e.line)
                    return sym.value
        finally:
            self.mod = saved
        self.err("not a constant expression", e.line)

    def fold(self, op, a, b, line):
        if op in ("/", "%") and b == 0:
            self.err("division by zero in constant", line)
        r = {"+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b,
             "/": lambda: int(abs(a) // abs(b)) * (1 if (a < 0) == (b < 0) else -1),
             "%": lambda: a - b * (int(abs(a) // abs(b)) * (1 if (a < 0) == (b < 0) else -1)),
             "&": lambda: a & b, "|": lambda: a | b, "^": lambda: a ^ b,
             "<<": lambda: a << b, ">>": lambda: a >> b,
             "==": lambda: int(a == b), "!=": lambda: int(a != b),
             "<": lambda: int(a < b), "<=": lambda: int(a <= b),
             ">": lambda: int(a > b), ">=": lambda: int(a >= b),
             "&&": lambda: int(bool(a and b)), "||": lambda: int(bool(a or b))}
        return r[op]()

    # ---- procedures ----------------------------------------------------
    def check_entry(self):
        m = self.prog.entry
        self.mod = m
        s = m.symbols.get("main")
        if s is None or s.kind != "proc":
            self.err("the entry module must define 'proc main'", 1)
        ok = (not s.ptypes) or (len(s.ptypes) == 2 and s.ptypes[0].kind == "int"
                                and s.ptypes[1].kind == "ptr")
        if not ok:
            self.err("main must take no parameters or (argc: i32, argv: ^^u8)", s.node.line)
        s.is_entry = True

    def check_proc(self, sym):
        self.mod = sym.mod
        self.proc = sym
        self.scopes = [{}]
        self.frame = 0
        self.loop_depth = 0
        n = len(sym.node.params)
        for i, ((pn, _), pt) in enumerate(zip(sym.node.params, sym.ptypes)):
            if pn in self.scopes[0]:
                self.err(f"duplicate parameter '{pn}'", sym.node.line)
            self.scopes[0][pn] = Symbol("param", pn, self.mod, ty=pt, off=16 + 8 * (n - 1 - i))
        self.block(sym.node.body, new_scope=True)
        sym.node.frame = T.align_up(self.frame, 16)

    def slot(self, ty):
        self.ensure_laid(ty)
        size = max(T.size_of(ty), 1)
        self.frame = T.align_up(self.frame + size, min(max(T.align_of(ty), 1), 8))
        return self.frame

    def lookup_local(self, name):
        for sc in reversed(self.scopes):
            if name in sc:
                return sc[name]
        return None

    def declare_local(self, name, ty, line):
        if name in self.scopes[-1]:
            self.err(f"'{name}' is already declared in this scope", line)
        sym = Symbol("local", name, self.mod, ty=ty, off=self.slot(ty))
        self.scopes[-1][name] = sym
        return sym

    # ---- statements ----------------------------------------------------
    def block(self, stmts, new_scope=True):
        if new_scope:
            self.scopes.append({})
        for s in stmts:
            self.stmt(s)
        if new_scope:
            self.scopes.pop()

    def cond(self, e):
        t = self.ex(e)
        if not T.is_scalar(T.decay(t)):
            self.err(f"condition must be a scalar, found {t}", e.line)

    def stmt(self, s):
        k = s.kind
        if k == "decl":
            ty = self.resolve_type(self.mod, s.tsyn, s.line) if s.tsyn else None
            if s.init is not None:
                it = self.ex(s.init)
                if ty is None:
                    ty = self.infer(it, s)
                else:
                    self.assignable(ty, it, s.line)
            if ty is T.VOID:
                self.err("variable cannot be void", s.line)
            s.rty = ty
            s.sym = self.declare_local(s.name, ty, s.line)
            s.sym.const = s.const
        elif k == "assign":
            lt = self.ex(s.lhs)
            self.need_lvalue(s.lhs)
            if getattr(s.lhs, "sym", None) is not None and getattr(s.lhs.sym, "const", False):
                self.err(f"cannot assign to constant '{s.lhs.sym.name}'", s.line)
            if s.lhs.kind == "ident" and s.lhs.sym.kind == "const":
                self.err(f"cannot assign to constant '{s.lhs.sym.name}'", s.line)
            if s.op == "=":
                self.assignable(lt, self.ex(s.rhs), s.line)
            else:
                s.bin = Node("bin", s.line, op=s.op[0], l=s.lhs, r=s.rhs)
                self.ex(s.bin)
                self.assignable(lt, s.bin.ty, s.line)
        elif k == "expr":
            self.ex(s.e)
        elif k == "return":
            rt = self.proc.rtype
            if s.e is None:
                if rt is not T.VOID:
                    self.err("this procedure must return a value", s.line)
            else:
                if rt is T.VOID:
                    self.err("this procedure does not return a value", s.line)
                self.assignable(rt, self.ex(s.e), s.line)
        elif k in ("break", "continue"):
            if self.loop_depth == 0:
                self.err(f"'{k}' outside of a loop", s.line)
        elif k == "if":
            for c, body in s.arms:
                self.cond(c)
                self.block(body)
            if s.els is not None:
                self.block(s.els)
        elif k == "while":
            self.cond(s.cond)
            self.loop_depth += 1
            self.block(s.body)
            self.loop_depth -= 1
        elif k == "for":
            for e in (s.lo, s.hi):
                if not T.is_intlike(self.ex(e)):
                    self.err("for-range bounds must be integers", e.line)
            self.scopes.append({})
            s.sym = self.declare_local(s.var, T.I64, s.line)
            s.end_off = self.slot(T.I64)
            self.loop_depth += 1
            self.block(s.body)
            self.loop_depth -= 1
            self.scopes.pop()
        elif k == "region":
            arena = self.prog.by_name["ix.mem"].symbols["arena"].ty
            self.scopes.append({})
            s.sym = self.declare_local(s.name, T.Ptr(arena), s.line)
            self.block(s.body)
            self.scopes.pop()
            s.mem = self.prog.by_name["ix.mem"]
        else:
            self.err(f"internal: unknown statement {k}", s.line)

    def infer(self, t, s):
        if t is T.LIT:
            return T.I64
        if t is T.NIL:
            return T.Ptr(T.VOID)
        if t is T.VOID:
            self.err("expression has no value", s.line)
        if t.kind == "arr":
            self.err("cannot copy an array; declare it with a type or take a pointer", s.line)
        return t

    def assignable(self, dst, src, line, what="value"):
        if src is T.VOID:
            self.err("expression has no value", line)
        ok = False
        if dst.kind in ("int", "bool"):
            ok = T.is_intlike(src)
        elif dst.kind == "ptr":
            if src.kind == "nil":
                ok = True
            elif src.kind in ("ptr", "arr"):
                tgt = src.to if src.kind == "ptr" else src.of
                ok = dst.to.kind == "void" or tgt.kind == "void" or T.same(dst.to, tgt)
        elif dst.kind == "struct":
            ok = src is dst
        if not ok:
            self.err(f"cannot use {src} where {dst} is expected", line)

    def need_lvalue(self, e):
        k = e.kind
        ok = (k == "ident" and e.sym.kind in ("local", "param", "global")) \
            or k in ("deref", "index", "member")
        if not ok:
            self.err("this expression cannot be assigned to or have its address taken", e.line)

    # ---- expressions ---------------------------------------------------
    def qualified(self, e):
        names = dotted_of(e)
        if not names or len(names) < 2 or self.lookup_local(names[0]):
            return None
        target = self.mod.aliases.get(tuple(names[:-1]))
        if target is None:
            return None
        sym = target.symbols.get(names[-1])
        if sym is None:
            self.err(f"module '{target.name}' has no member '{names[-1]}'", e.line)
        return sym

    def bind(self, e, sym):
        """Turn e into a resolved reference to sym."""
        e.kind, e.sym = "ident", sym
        if sym.kind == "const":
            e.ty = sym.ty
        elif sym.kind in ("local", "param", "global"):
            e.ty = sym.ty
        elif sym.kind == "proc":
            e.ty = T.VOID
        else:
            self.err(f"'{sym.name}' is a type, not a value", e.line)
        return e.ty

    def ex(self, e):
        t = self._ex(e)
        e.ty = t
        return t

    def _ex(self, e):
        k = e.kind
        if k == "int":
            e.val = int(e.text.replace("_", ""), 0)
            return T.LIT
        if k == "char":
            e.val = unescape(e.text[1:-1], e.line, self.mod.filename)[0]
            return T.U8
        if k == "float":
            self.err("floating point is not supported in NIX-2612b", e.line)
        if k == "str":
            e.data = unescape(e.text[1:-1], e.line, self.mod.filename)
            return T.Ptr(T.U8)
        if k == "lit":
            return T.NIL if e.text == "nil" else T.BOOL
        if k == "ident":
            if getattr(e, "sym", None) is not None:
                return self.bind(e, e.sym)
            sym = self.lookup_local(e.name) or self.mod.symbols.get(e.name)
            if sym is None:
                if (e.name,) in self.mod.aliases:
                    self.err(f"module '{e.name}' used as a value", e.line)
                self.err(f"unknown name '{e.name}'", e.line)
            return self.bind(e, sym)
        if k == "member":
            sym = self.qualified(e)
            if sym is not None:
                return self.bind(e, sym)
            bt = self.ex(e.e)
            if bt.kind == "ptr" and bt.to.kind == "struct":
                self.err(f"'{e.name}' is accessed through a pointer: write p^.{e.name} to dereference first", e.line)
            if bt.kind != "struct":
                self.err(f"'{e.name}': {bt} has no fields", e.line)
            for fname, fty, off in bt.fields:
                if fname == e.name:
                    e.off = off
                    return fty
            self.err(f"struct {bt.name} has no field '{e.name}'", e.line)
        if k == "call":
            return self.call(e)
        if k == "index":
            bt = T.decay(self.ex(e.e))
            if bt.kind != "ptr" or bt.to.kind == "void":
                self.err(f"cannot index {bt}", e.line)
            if not T.is_intlike(self.ex(e.idx)):
                self.err("index must be an integer", e.line)
            self.ensure_laid(bt.to)
            e.esize = T.size_of(bt.to)
            return bt.to
        if k == "deref":
            bt = self.ex(e.e)
            if bt.kind != "ptr" or bt.to.kind == "void":
                self.err(f"cannot dereference {bt}", e.line)
            self.ensure_laid(bt.to)
            return bt.to
        if k == "addr":
            t = self.ex(e.e)
            self.need_lvalue(e.e)
            return T.Ptr(t)
        if k == "un":
            t = self.ex(e.e)
            if e.op == "!":
                if not T.is_scalar(T.decay(t)):
                    self.err("'not' needs a scalar", e.line)
                return T.BOOL
            if not T.is_intlike(t):
                self.err(f"operator needs an integer, found {t}", e.line)
            return T.promote(t, t)
        if k == "bin":
            return self.binary(e)
        if k == "cast":
            dst = self.resolve_type(self.mod, e.tsyn, e.line)
            src = T.decay(self.ex(e.e))
            if not (T.is_scalar(dst) and T.is_scalar(src)):
                self.err(f"cannot cast {src} to {dst}", e.line)
            return dst
        if k == "sizeof":
            t = self.resolve_type(self.mod, e.tsyn, e.line)
            self.ensure_laid(t)
            e.val = T.size_of(t)
            return T.U64
        self.err(f"internal: unknown expression {k}", e.line)

    def call(self, e):
        fn = e.fn
        if fn.kind == "ident" and fn.name == "syscall" and not self.lookup_local("syscall") \
                and "syscall" not in self.mod.symbols:
            if not 1 <= len(e.args) <= 7:
                self.err("syscall takes a number and up to 6 arguments", e.line)
            for a in e.args:
                if not T.is_scalar(T.decay(self.ex(a))):
                    self.err("syscall arguments must be scalars", a.line)
            e.builtin = "syscall"
            return T.I64
        sym = self.qualified(fn) if fn.kind == "member" else None
        if sym is None and fn.kind == "ident":
            sym = self.lookup_local(fn.name) or self.mod.symbols.get(fn.name)
            if sym is None:
                self.err(f"unknown procedure '{fn.name}'", e.line)
        if sym is None or sym.kind != "proc":
            self.err("only procedures can be called", e.line)
        fn.kind, fn.sym, fn.ty = "ident", sym, T.VOID
        if len(e.args) != len(sym.ptypes):
            self.err(f"'{sym.name}' takes {len(sym.ptypes)} argument(s), got {len(e.args)}", e.line)
        for a, pt in zip(e.args, sym.ptypes):
            self.assignable(pt, self.ex(a), a.line)
        e.sym = sym
        return sym.rtype

    def binary(self, e):
        op = e.op
        lt, rt = T.decay(self.ex(e.l)), T.decay(self.ex(e.r))
        if lt is T.VOID or rt is T.VOID:
            self.err("expression has no value", e.line)
        if op in ("&&", "||"):
            if not (T.is_scalar(lt) and T.is_scalar(rt)):
                self.err("'and'/'or' need scalar operands", e.line)
            return T.BOOL
        if op in COMPARE:
            if lt.kind in ("ptr", "nil") and rt.kind in ("ptr", "nil"):
                e.cty = T.U64
            elif T.is_intlike(lt) and T.is_intlike(rt):
                e.cty = T.promote(lt, rt)
            else:
                self.err(f"cannot compare {lt} with {rt}", e.line)
            return T.BOOL
        if op in ("+", "-") and (lt.kind == "ptr" or rt.kind == "ptr"):
            return self.ptr_arith(e, lt, rt)
        if not (T.is_intlike(lt) and T.is_intlike(rt)):
            self.err(f"operator '{op}' cannot be applied to {lt} and {rt}", e.line)
        e.cty = T.promote(lt, lt) if op in ("<<", ">>") else T.promote(lt, rt)
        return e.cty

    def ptr_arith(self, e, lt, rt):
        op = e.op
        if lt.kind == "ptr" and T.is_intlike(rt):
            e.pmode, p = "p+i", lt
        elif op == "+" and T.is_intlike(lt) and rt.kind == "ptr":
            e.pmode, p = "i+p", rt
        elif op == "-" and lt.kind == "ptr" and rt.kind == "ptr":
            if not T.same(lt, rt):
                self.err("subtracting pointers of different types", e.line)
            e.pmode, p = "p-p", lt
        else:
            self.err(f"invalid pointer arithmetic: {lt} {op} {rt}", e.line)
        self.ensure_laid(p.to)
        e.psize = max(T.size_of(p.to), 1) if p.to.kind != "void" else 1
        return T.I64 if e.pmode == "p-p" else p
