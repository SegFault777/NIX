# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Semantic analysis: name resolution, type checking, struct/enum layout,
constant folding, visibility, and register/frame planning.

Every expression node gets `.ty` (type) and `.cv` (compile-time value or
None); every variable reference gets `.sym`; every procedure gets its frame
plan (`frame`, `saved`, promoted-register assignments)."""
import copy

from . import types as T
from .ast import Node
from .errors import NixError
from .parser import node_to_type

COMPARE = {"==", "!=", "<", "<=", ">", ">="}
ESCAPES = {"n": 10, "t": 9, "r": 13, "0": 0, "\\": 92, '"': 34, "'": 39}
PROMOTE_REGS = ["rbx", "r12", "r13", "r14", "r15"]
RESERVED_TYPES = {"f32", "f64"}


class Symbol:
    def __init__(self, kind, name, mod, **kw):
        self.kind, self.name, self.mod = kind, name, mod
        self.pub = False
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
    """Normalise a Python int to the value range of an integer-like type."""
    ty = T.rep(ty)
    if ty.kind != "int":
        return v
    bits = ty.size * 8
    v &= (1 << bits) - 1
    return v - (1 << bits) if ty.signed and v >> (bits - 1) else v


def c_div(a, b):
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


HW_BUILTINS = {"outb": 2, "inb": 1, "halt": 0}


class Sema:
    def __init__(self, program):
        self.prog = program
        self.mod = None
        self.scopes = []
        self.syms = []
        self.tmap = {}              # type parameters of the generic being instantiated
        self.insts = {}             # (generic symbol id, argument types) -> instance symbol
        self.pending = []           # generic procedure instances waiting for a body check
        self.nstatic = 0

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
            for s in list(m.symbols.values()):
                if s.kind == "type":
                    self.define_type(s)
        for m in mods:
            self.mod = m
            for s in list(m.symbols.values()):
                self.resolve_symbol(s)
        for m in mods:
            self.mod = m
            for s in list(m.symbols.values()):
                if s.kind == "proc":
                    self.check_proc(s)
        while self.pending:
            self.check_proc(self.pending.pop(0))
        self.check_entry()

    def declare(self, m):
        self.mod = m
        for it in m.items:
            k = it.kind
            if k not in ("struct", "enum", "alias", "const", "gvar", "proc"):
                continue
            if it.name in m.symbols:
                self.err(f"'{it.name}' is already defined", it.line)
            kind = {"struct": "type", "enum": "type", "alias": "type", "const": "const",
                    "gvar": "global", "proc": "proc"}[k]
            tparams = getattr(it, "tparams", [])
            if tparams:
                kind = "gproc" if k == "proc" else "gtype"
            sym = Symbol(kind, it.name, m, node=it, pub=getattr(it, "pub", False),
                         tparams=tparams)
            if kind == "type":
                full = it.name if m is self.prog.entry else f"{m.name}.{it.name}"
                sym.tkind, sym.state, sym.ty = k, 0, None
                if k == "struct":
                    sym.ty = T.Struct(full, sym)
                elif k == "enum":
                    sym.ty = T.EnumT(full, sym)
            if kind == "gtype":
                sym.tkind = k
            m.symbols[it.name] = sym

    # ---- types ---------------------------------------------------------
    def find(self, mod, names, line):
        """Resolve a (possibly module-qualified) name to (symbol, remaining names)."""
        for k in range(len(names) - 1, 0, -1):
            target = mod.aliases.get(tuple(names[:k]))
            if target is not None:
                sym = target.symbols.get(names[k])
                if sym is None:
                    self.mod = mod
                    self.err(f"module '{target.name}' has no member '{names[k]}'", line)
                if target is not mod and not sym.pub:
                    self.mod = mod
                    self.err(f"'{sym.name}' is private to module '{target.name}'", line)
                return sym, names[k + 1:]
        sym = mod.symbols.get(names[0])
        return (sym, names[1:]) if sym else (None, names)

    def type_of(self, sym):
        self.define_type(sym)
        return sym.ty

    def resolve_type(self, mod, ty, line, lazy=False):
        """Resolve a syntactic type.  Under a pointer (`lazy`) structs and enums
        are not laid out yet, which allows recursive types such as ^Node."""
        if ty[0] == "ptr":
            return T.Ptr(self.resolve_type(mod, ty[1], line, True))
        if ty[0] == "slice":
            return T.Slice(self.resolve_type(mod, ty[1], line, True))
        if ty[0] == "gen":
            sym, rest = self.find(mod, ty[1], line)
            if sym is None or sym.kind != "gtype" or rest:
                self.mod = mod
                self.err(f"'{'.'.join(ty[1])}' is not a generic type", line)
            args = [self.resolve_type(mod, a, line, lazy) for a in ty[2]]
            return self.instantiate_type(sym, args, line)
        if ty[0] == "arr":
            n = self.const_eval(mod, ty[1])
            if n < 0:
                self.mod = mod
                self.err("array length must not be negative", line)
            return T.Arr(n, self.resolve_type(mod, ty[2], line))
        if ty[0] == "fn":
            return T.FnT([self.resolve_type(mod, p, line, True) for p in ty[1]],
                         self.resolve_type(mod, ty[2], line, True))
        names = ty[1]
        if len(names) == 1 and names[0] in self.tmap:
            return self.tmap[names[0]]
        if len(names) == 1 and names[0] in T.BUILTIN:
            return T.BUILTIN[names[0]]
        if len(names) == 1 and names[0] in RESERVED_TYPES:
            self.mod = mod
            self.err(f"'{names[0]}' is reserved: floating point is not part of the language yet", line)
        sym, rest = self.find(mod, names, line)
        if sym is not None and sym.kind == "gtype" and not rest:
            self.mod = mod
            self.err(f"generic type '{sym.name}' needs type arguments: {sym.name}[{', '.join(sym.tparams)}]", line)
        if sym is None or sym.kind != "type" or rest:
            self.mod = mod
            self.err(f"unknown type '{'.'.join(names)}'", line)
        if lazy and sym.tkind in ("struct", "enum"):
            return sym.ty
        return self.type_of(sym)

    def ensure_laid(self, t):
        if t.kind == "struct":
            self.define_type(t.sym)
        elif t.kind in ("arr", "slice"):
            self.ensure_laid(t.of)

    def define_type(self, sym):
        if sym.state == 2:
            return
        if sym.state == 1:
            saved = self.mod
            self.mod = sym.mod
            self.err(f"type '{sym.name}' is defined in terms of itself", sym.node.line)
        sym.state = 1
        saved = self.mod
        saved_map = self.tmap
        self.mod = sym.mod
        self.tmap = getattr(sym, "tmap", {})
        n = sym.node
        if sym.tkind == "struct":
            self.layout_struct(sym)
        elif sym.tkind == "enum":
            self.layout_enum(sym)
        else:
            sym.ty = self.resolve_type(sym.mod, n.tsyn, n.line)
        sym.state = 2
        self.mod = saved
        self.tmap = saved_map

    def layout_struct(self, sym):
        st, n = sym.ty, sym.node
        st.union = getattr(n, "union", False)
        off, al, names = 0, 1, set()
        for fname, fsyn in n.fields:
            if fname in names:
                self.err(f"duplicate field '{fname}'", n.line)
            names.add(fname)
            t = self.resolve_type(sym.mod, fsyn, n.line)
            if t is T.VOID:
                self.err("field cannot be void", n.line)
            self.ensure_laid(t)
            a = T.align_of(t)
            if st.union:
                st.fields.append((fname, t, 0))
                off = max(off, T.size_of(t))
            else:
                off = T.align_up(off, a)
                st.fields.append((fname, t, off))
                off += T.size_of(t)
            al = max(al, a)
        st.size, st.align, st.laid = T.align_up(off, al), al, True

    def layout_enum(self, sym):
        et, n = sym.ty, sym.node
        if n.base is not None:
            b = self.resolve_type(sym.mod, n.base, n.line)
            if b.kind != "int":
                self.err("an enum's underlying type must be an integer type", n.line)
            et.base = b
        nxt, seen = 0, set()
        for mname, mexpr in n.members:
            if mname in seen:
                self.err(f"duplicate enum member '{mname}'", n.line)
            seen.add(mname)
            v = self.const_eval(sym.mod, mexpr) if mexpr is not None else nxt
            if wrap(v, et.base) != v:
                self.err(f"enum value {v} does not fit in {et.base}", n.line)
            et.members.append((mname, v))
            nxt = v + 1

    # ---- constants -----------------------------------------------------
    def const_eval(self, mod, e):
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
                if not T.is_intlike(t):
                    self.err("only integer casts are allowed in constants", e.line)
                return wrap(self.const_eval(mod, e.e), t)
            if k in ("ident", "member"):
                names = dotted_of(e)
                sym, rest = self.find(mod, names, e.line) if names else (None, [])
                if sym is not None and sym.kind == "const" and not rest:
                    if not hasattr(sym, "value"):
                        self.mod = sym.mod
                        self.resolve_symbol(sym)
                        self.mod = mod
                    if sym.value is None:
                        self.err(f"constant '{sym.name}' depends on itself", e.line)
                    return sym.value
                if sym is not None and sym.kind == "type" and len(rest) == 1:
                    t = self.type_of(sym)
                    if t.kind == "enum":
                        for mname, v in t.members:
                            if mname == rest[0]:
                                return v
                        self.err(f"enum {t.name} has no member '{rest[0]}'", e.line)
        finally:
            self.mod = saved
        self.err("not a constant expression", e.line)

    def fold(self, op, a, b, line):
        if op in ("/", "%") and b == 0:
            self.err("division by zero in constant", line)
        if op in ("<<", ">>") and not 0 <= b < 64:
            self.err("shift count out of range in constant", line)
        r = {"+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b,
             "/": lambda: c_div(a, b), "%": lambda: a - b * c_div(a, b),
             "&": lambda: a & b, "|": lambda: a | b, "^": lambda: a ^ b,
             "<<": lambda: a << b, ">>": lambda: a >> b,
             "==": lambda: int(a == b), "!=": lambda: int(a != b),
             "<": lambda: int(a < b), "<=": lambda: int(a <= b),
             ">": lambda: int(a > b), ">=": lambda: int(a >= b),
             "&&": lambda: int(bool(a and b)), "||": lambda: int(bool(a or b))}
        return r[op]()

    # ---- declarations --------------------------------------------------
    def resolve_symbol(self, s):
        n = s.node
        if s.kind == "const":
            if getattr(s, "value", None) is not None:
                return
            s.ty = self.resolve_type(self.mod, n.tsyn, n.line)
            if not T.is_intlike(s.ty):
                self.err("constants must be integers, bools or enums", n.line)
            s.value = None
            s.value = wrap(self.const_eval(self.mod, n.init), s.ty)
        elif s.kind == "global":
            s.ty = self.resolve_type(self.mod, n.tsyn, n.line)
            self.ensure_laid(s.ty)
            s.init = None
            if n.init is not None:
                self.global_init(s, n)
        elif s.kind == "proc":
            self.resolve_signature(s)

    def resolve_signature(self, s):
        n = s.node
        s.ptypes = []
        for pn, pt in n.params:
            t = self.resolve_type(self.mod, pt, n.line)
            if t is T.VOID or t.kind == "arr":
                self.err(f"parameter '{pn}' cannot be {'void' if t is T.VOID else 'an array; pass a pointer or a slice'}", n.line)
            self.ensure_laid(t)
            s.ptypes.append(t)
        s.rtype = self.resolve_type(self.mod, n.ret, n.line)
        if s.rtype.kind == "arr":
            self.err("procedures cannot return arrays; use a pointer or a slice", n.line)
        self.ensure_laid(s.rtype)
        s.sret = T.is_struct_like(s.rtype)
        s.fnty = T.FnT(list(s.ptypes), s.rtype)

    # ---- generics ------------------------------------------------------
    def instantiate_type(self, gsym, args, line):
        if len(args) != len(gsym.tparams):
            self.err(f"'{gsym.name}' takes {len(gsym.tparams)} type argument(s), got {len(args)}", line)
        key = (id(gsym), tuple(T.type_str(a) for a in args))
        inst = self.insts.get(key)
        if inst is None:
            disp = f"{gsym.name}[{', '.join(T.type_str(a) for a in args)}]"
            full = disp if gsym.mod is self.prog.entry else f"{gsym.mod.name}.{disp}"
            node = copy.deepcopy(gsym.node)
            node.tparams = []
            inst = Symbol("type", disp, gsym.mod, node=node, pub=True, tkind="struct", state=0,
                          tmap=dict(zip(gsym.tparams, args)), tparams=[])
            inst.ty = T.Struct(full, inst)
            inst.ty.gen = (gsym, args)
            self.insts[key] = inst
        return inst.ty

    def instantiate_proc(self, gsym, args, line):
        key = (id(gsym), tuple(T.type_str(a) for a in args))
        inst = self.insts.get(key)
        if inst is None:
            self.nstatic += 1
            node = copy.deepcopy(gsym.node)
            node.tparams = []
            inst = Symbol("proc", f"{gsym.name}__{self.nstatic}", gsym.mod, node=node, pub=True,
                          tparams=[], tmap=dict(zip(gsym.tparams, args)),
                          disp=f"{gsym.name}[{', '.join(T.type_str(a) for a in args)}]")
            self.insts[key] = inst
            saved = (self.mod, self.tmap)
            self.mod, self.tmap = gsym.mod, inst.tmap
            self.resolve_signature(inst)
            self.mod, self.tmap = saved
            self.pending.append(inst)
        return inst

    def path_symbol(self, node):
        """The top-level symbol a plain name / module path designates, or None."""
        names = dotted_of(node)
        if not names or self.lookup_local(names[0]):
            return None
        sym, rest = self.find(self.mod, names, node.line)
        return sym if sym is not None and not rest else None

    def unify(self, pat, aty, tparams, binds, weak):
        k = pat[0]
        if k == "name" and len(pat[1]) == 1 and pat[1][0] in tparams:
            n = pat[1][0]
            if aty.kind == "lit":
                weak.setdefault(n, T.I64)
            elif aty.kind != "nil" and n not in binds:
                binds[n] = T.decay(aty)
        elif k == "ptr" and aty.kind in ("ptr", "arr"):
            self.unify(pat[1], aty.to if aty.kind == "ptr" else aty.of, tparams, binds, weak)
        elif k == "slice" and aty.kind in ("slice", "arr"):
            self.unify(pat[1], aty.of, tparams, binds, weak)
        elif k == "arr" and aty.kind == "arr":
            self.unify(pat[2], aty.of, tparams, binds, weak)
        elif k == "fn" and aty.kind == "fn" and len(pat[1]) == len(aty.params):
            for p, a in zip(pat[1], aty.params):
                self.unify(p, a, tparams, binds, weak)
            self.unify(pat[2], aty.ret, tparams, binds, weak)
        elif k == "gen" and aty.kind == "struct" and aty.gen is not None \
                and len(aty.gen[1]) == len(pat[2]):
            for p, a in zip(pat[2], aty.gen[1]):
                self.unify(p, a, tparams, binds, weak)

    def generic_call_target(self, e):
        """Resolve a call to a generic procedure -> (instance symbol) or None."""
        fn = e.fn
        explicit = []
        base = fn
        if fn.kind == "index" and getattr(fn, "targs", None):
            base, explicit = fn.e, fn.targs
        g = self.path_symbol(base)
        if g is None or g.kind != "gproc":
            if explicit and g is not None and g.kind == "proc":
                self.err(f"'{g.name}' is not generic", e.line)
            return None
        tp = g.tparams
        binds = {}
        for i, a in enumerate(explicit):
            if i >= len(tp):
                self.err(f"'{g.name}' takes {len(tp)} type argument(s)", e.line)
            binds[tp[i]] = self.resolve_type(self.mod, node_to_type(a), e.line)
        weak = {}
        if len(e.args) != len(g.node.params):
            self.err(f"'{g.name}' takes {len(g.node.params)} argument(s), got {len(e.args)}", e.line)
        for a, (_, psyn) in zip(e.args, g.node.params):
            self.unify(psyn, self.ex(a), tp, binds, weak)
        for n in tp:
            if n not in binds:
                if n in weak:
                    binds[n] = weak[n]
                else:
                    self.err(f"cannot infer type parameter '{n}' of '{g.name}'; write {g.name}[...]({', '.join('...' for _ in e.args)})", e.line)
        return self.instantiate_proc(g, [binds[n] for n in tp], e.line)

    def global_init(self, s, n):
        t = s.ty
        if not T.is_scalar(t):
            self.err("only scalar globals can have an initializer", n.line)
        e = n.init
        if e.kind == "str":
            if t.kind != "ptr" or t.to.kind not in ("void", "int") or (t.to.kind == "int" and t.to is not T.U8):
                self.err("a string initializer needs a ^u8 or ^void global", n.line)
            s.init = ("str", unescape(e.text[1:-1], e.line, self.mod.filename))
        elif e.kind == "lit" and e.text == "nil":
            if t.kind not in ("ptr", "fn"):
                self.err("nil can only initialise pointers", n.line)
            s.init = ("int", 0)
        else:
            if not T.is_intlike(t):
                self.err("initializer must be a constant of the global's type", n.line)
            s.init = ("int", wrap(self.const_eval(self.mod, e), t))

    # ---- procedures ----------------------------------------------------
    def check_entry(self):
        m = self.prog.entry
        self.mod = m
        s = m.symbols.get("main")
        if s is None or s.kind != "proc":
            self.err("the entry module must define 'proc main'", 1)
        ok = (not s.ptypes) or (len(s.ptypes) == 2 and s.ptypes[0].kind == "int"
                                and s.ptypes[1].kind == "ptr")
        if not ok or s.sret:
            self.err("main must take no parameters or (argc: i32, argv: ^^u8)", s.node.line)
        s.is_entry = True

    def new_sym(self, kind, name, ty, **kw):
        sym = Symbol(kind, name, self.mod, ty=ty, weight=0, addr_taken=False, reg=None,
                     disp=None, const=False, indirect=False, **kw)
        self.syms.append(sym)
        return sym

    def new_temp(self, ty):
        self.ensure_laid(ty)
        t = self.new_sym("local", "$tmp", ty)
        t.addr_taken = True
        return t

    def check_proc(self, sym):
        self.mod = sym.mod
        self.tmap = getattr(sym, "tmap", {})
        self.proc = sym
        self.scopes = [{}]
        self.syms = []
        self.loops = []
        self.loop_depth = 0
        self.loop_w = 1
        self.in_defer = 0
        node = sym.node
        node.psyms = []
        idx = 0
        if sym.sret:
            sret = self.new_sym("param", "$sret", T.Ptr(T.VOID), argidx=0)
            node.psyms.append(sret)
            node.sret_sym = sret
            idx = 1
        for (pn, _), pt in zip(node.params, sym.ptypes):
            if pn in self.scopes[0]:
                self.err(f"duplicate parameter '{pn}'", node.line)
            p = self.new_sym("param", pn, pt, argidx=idx)
            p.indirect = T.is_struct_like(pt)     # passed as pointer to a private copy
            self.scopes[0][pn] = p
            node.psyms.append(p)
            idx += 1
        for p in node.psyms:
            p.stack_arg = (p.argidx - 6 if p.argidx >= 6 else None) if self.prog.target.arch == "x86_64" \
                else p.argidx                  # other backends pass every argument on the stack
        self.block(node.body, new_scope=True)
        self.finalize(node)
        self.tmap = {}

    def finalize(self, node):
        """Decide which scalars live in callee-saved registers and lay out the frame."""
        cands = [s for s in self.syms if not s.addr_taken and s.weight > 0 and self.prog.target.arch == "x86_64"
                 and (T.is_scalar(s.ty) or s.indirect)]
        cands.sort(key=lambda s: -s.weight)
        for s, r in zip(cands, PROMOTE_REGS):
            s.reg = r
        node.saved = PROMOTE_REGS[:min(len(cands), len(PROMOTE_REGS))]
        off = 8 * len(node.saved)
        base = off
        for s in self.syms:
            if s.reg:
                continue
            if s.kind == "param" and s.stack_arg is not None:
                tg = self.prog.target
                if tg.arch == "x86_64":
                    s.disp = 16 + 8 * s.stack_arg
                else:                          # pushed left to right: argument 0 is the deepest
                    s.disp = tg.arg_base + tg.arg_slot * (len(node.psyms) - 1 - s.argidx)
                continue
            if s.indirect or s.kind == "param":
                size, al = 8, 8
            else:
                size, al = max(T.size_of(s.ty), 1), min(max(T.align_of(s.ty), 1), 8)
            off = T.align_up(off + size, al)
            s.disp = -off
        node.frame = T.align_up(off - base, 8)

    def lookup_local(self, name):
        for sc in reversed(self.scopes):
            if name in sc:
                return sc[name]
        return None

    def declare_local(self, name, ty, line):
        if name in self.scopes[-1]:
            self.err(f"'{name}' is already declared in this scope", line)
        self.ensure_laid(ty)
        sym = self.new_sym("local", name, ty)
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

    def use(self, sym, n=1):
        sym.weight += n * self.loop_w

    def in_loop(self, body_fn, label=None):
        self.loops.append(label)
        self.loop_depth += 1
        old = self.loop_w
        self.loop_w = min(old * 8, 8 ** 4)
        body_fn()
        self.loop_w = old
        self.loop_depth -= 1
        self.loops.pop()

    def stmt(self, s):
        k = s.kind
        if k == "decl":
            ty = self.resolve_type(self.mod, s.tsyn, s.line) if s.tsyn else None
            if s.init is not None:
                it = self.ex(s.init)
                if ty is None:
                    ty = self.infer(it, s)
                else:
                    self.assignable(ty, it, s.line, init=s.init)
            if ty is T.VOID:
                self.err("variable cannot be void", s.line)
            s.rty = ty
            if getattr(s, "constexpr", False):
                if s.init.cv is None or not T.is_intlike(ty):
                    self.err(f"the initializer of constant '{s.name}' must be a constant integer, bool or enum expression", s.line)
            s.sym = self.declare_local(s.name, ty, s.line)
            s.sym.const = s.const
            if getattr(s, "constexpr", False):
                s.sym.cv = wrap(s.init.cv, ty)
            self.use(s.sym)
        elif k == "assign":
            lt = self.ex(s.lhs)
            self.need_lvalue(s.lhs)
            root = self.root_var(s.lhs)
            if root is not None and root.const:
                self.err(f"cannot modify constant '{root.name}'", s.line)
            if s.op == "=":
                rt = self.ex(s.rhs)
                self.assignable(lt, rt, s.line, init=s.rhs)
                if lt.kind == "slice" and rt.kind != "slice":
                    s.convtmp = self.new_temp(lt)
            else:
                s.bin = Node("bin", s.line, op=s.op[0], l=s.lhs, r=s.rhs)
                self.ex(s.bin)
                self.assignable(lt, s.bin.ty, s.line)
        elif k == "expr":
            self.ex(s.e)
        elif k == "return":
            if self.in_defer:
                self.err("'return' is not allowed inside a defer block", s.line)
            rt = self.proc.rtype
            if s.e is None:
                if rt is not T.VOID:
                    self.err("this procedure must return a value", s.line)
            else:
                if rt is T.VOID:
                    self.err("this procedure does not return a value", s.line)
                self.assignable(rt, self.ex(s.e), s.line, init=s.e)
            if self.proc.sret:
                self.use(self.proc.node.sret_sym)
        elif k in ("break", "continue"):
            if self.in_defer:
                self.err(f"'{k}' is not allowed inside a defer block", s.line)
            if self.loop_depth == 0:
                self.err(f"'{k}' outside of a loop", s.line)
            if s.label is not None and s.label not in self.loops:
                self.err(f"no enclosing loop is labeled '{s.label}'", s.line)
        elif k == "if":
            for c, body in s.arms:
                self.cond(c)
                self.block(body)
            if s.els is not None:
                self.block(s.els)
        elif k == "while":
            def body():
                self.cond(s.cond)
                self.block(s.body)
            self.in_loop(body, s.label)
        elif k == "loop":
            self.in_loop(lambda: self.block(s.body), s.label)
        elif k == "for":
            for e in (s.lo, s.hi):
                if not T.is_intlike(self.ex(e)):
                    self.err("for-range bounds must be integers", e.line)
            self.scopes.append({})
            s.sym = self.declare_local(s.var, T.I64, s.line)
            s.sym.const = True                      # the loop variable is read-only
            s.end_sym = self.new_sym("local", "$end", T.I64)
            wend = 1 if s.hi.cv is None else 0
            self.in_loop(lambda: (self.use(s.sym, 3), self.use(s.end_sym, wend), self.block(s.body)),
                         s.label)
            self.scopes.pop()
        elif k == "foreach":
            self.foreach(s)
        elif k == "static":
            self.static_var(s)
        elif k == "match":
            self.match(s)
        elif k == "region":
            arena = self.prog.by_name["ix.mem"].symbols["arena"].ty
            self.scopes.append({})
            s.sym = self.declare_local(s.name, T.Ptr(arena), s.line)
            self.use(s.sym)
            self.block(s.body)
            self.scopes.pop()
            s.mem = self.prog.by_name["ix.mem"]
        elif k == "defer":
            self.in_defer += 1
            self.block(s.body, new_scope=True)
            self.in_defer -= 1
        else:
            self.err(f"internal: unknown statement {k}", s.line)

    def match(self, s):
        st = self.ex(s.subject)
        if not T.is_intlike(st) or st is T.LIT and s.subject.cv is None:
            self.err(f"cannot match on {st}", s.line)
        seen = []                              # (lo, hi) intervals already matched
        for vals, body in s.cases:
            for v in vals:
                nodes = list(v[1:]) if isinstance(v, tuple) else [v]
                for x in nodes:
                    vt = self.ex(x)
                    if x.cv is None:
                        self.err("a 'when' value must be a constant", x.line)
                    if st.kind == "enum" and not (vt.kind == "enum" and vt is st):
                        self.err(f"'when' value must be a member of {st.name}", x.line)
                    if st.kind != "enum" and vt.kind == "enum":
                        self.err("cannot match an integer against an enum member", x.line)
                lo, hi = nodes[0].cv, nodes[-1].cv
                if lo > hi:
                    self.err(f"empty range {lo}..={hi} in 'when'", nodes[0].line)
                if any(lo <= b and a <= hi for a, b in seen):
                    self.err(f"duplicate 'when' value {lo}" if lo == hi else
                             f"overlapping 'when' values {lo}..={hi}", nodes[0].line)
                seen.append((lo, hi))
            self.block(body)
        if s.els is not None:
            self.block(s.els)

    def infer(self, t, s):
        if t is T.LIT:
            return T.I64
        if t is T.NIL:
            return T.Ptr(T.VOID)
        if t is T.VOID:
            self.err("expression has no value", s.line)
        if t.kind == "arr" and s.init.kind != "alit":
            self.err("cannot copy an array; declare it with a type or take a pointer", s.line)
        return t

    def assignable(self, dst, src, line, what="value", init=None):
        if src is T.VOID:
            self.err("expression has no value", line)
        ok = False
        if dst.kind in ("int", "bool"):
            ok = T.is_intlike(src)
        elif dst.kind == "enum":
            ok = src is dst
        elif dst.kind == "ptr":
            if src.kind == "nil":
                ok = True
            elif src.kind in ("ptr", "arr"):
                tgt = src.to if src.kind == "ptr" else src.of
                ok = dst.to.kind == "void" or tgt.kind == "void" or T.same(dst.to, tgt)
        elif dst.kind == "slice":
            ok = ((src.kind == "slice" and T.same(dst.of, src.of))
                  or (src.kind == "arr" and T.same(dst.of, src.of))
                  or (init is not None and init.kind == "str" and dst.of is T.U8))
        elif dst.kind == "fn":
            ok = src.kind == "nil" or (src.kind == "fn" and T.same(dst, src))
        elif dst.kind == "struct":
            ok = src is dst
        elif dst.kind == "arr":
            ok = init is not None and init.kind == "alit" and T.same(dst, src)
        if not ok:
            self.err(f"cannot use {src} where {dst} is expected", line)

    def is_lvalue(self, e):
        k = e.kind
        if k == "ident":
            return e.sym.kind in ("local", "param", "global")
        if k in ("deref", "index"):
            return True
        if k == "member":
            return self.is_lvalue(e.e) or e.e.kind in ("deref", "index")
        return False

    def need_lvalue(self, e):
        if not self.is_lvalue(e):
            self.err("this expression cannot be assigned to or have its address taken", e.line)

    def root_var(self, e):
        """The variable a field/element path starts from, if no pointer is crossed."""
        while True:
            if e.kind == "member":
                e = e.e
            elif e.kind == "index" and T.decay(e.e.ty) is not e.e.ty:
                e = e.e
            else:
                break
        return e.sym if e.kind == "ident" and e.sym.kind in ("local", "param") else None

    # ---- expressions ---------------------------------------------------
    def bind(self, e, sym):
        e.kind, e.sym = "ident", sym
        if sym.kind == "const":
            e.ty = sym.ty
        elif sym.kind in ("local", "param"):
            e.ty = sym.ty
            self.use(sym)
        elif sym.kind == "global":
            e.ty = sym.ty
        elif sym.kind == "proc":
            e.ty = sym.fnty
        elif sym.kind == "gproc":
            self.err(f"generic procedure '{sym.name}' needs type arguments: write {sym.name}[...]", e.line)
        else:
            self.err(f"'{sym.name}' is a type, not a value", e.line)
        return e.ty

    def ex(self, e):
        if getattr(e, "_typed", False):
            return e.ty
        t = self._ex(e)
        e.ty = t
        e.cv = self._cv(e)
        e._typed = True
        return t

    def _cv(self, e):
        k = e.kind
        if k in ("int", "char"):
            return e.val
        if k == "lit":
            return None if e.text == "nil" else (1 if e.text == "true" else 0)
        if k == "econst" or k == "sizeof":
            return e.val
        if k == "ident":
            return e.sym.value if e.sym.kind == "const" else getattr(e.sym, "cv", None)
        if k == "un" and e.e.cv is not None:
            v = e.e.cv
            r = {"-": -v, "~": ~v, "!": int(not v)}[e.op]
            return r if e.op == "!" else self.fit(r, e.ty)
        if k == "bin" and e.l.cv is not None and e.r.cv is not None:
            a, b, op = e.l.cv, e.r.cv, e.op
            if op in ("/", "%") and b == 0 or op in ("<<", ">>") and not 0 <= b < 64:
                return None
            cty = getattr(e, "cty", None)
            if cty is not None and cty is not T.LIT:
                a, b = wrap(a, cty), wrap(b, cty)
            if getattr(e, "pmode", None):
                return None
            r = self.fold(op, a, b, e.line)
            return r if e.ty is T.BOOL else self.fit(r, e.ty)
        if k == "cast" and e.e.cv is not None and T.is_intlike(e.ty):
            return wrap(e.e.cv, e.ty) if e.ty is not T.BOOL else int(bool(e.e.cv))
        return None

    @staticmethod
    def fit(v, ty):
        if ty is T.LIT:
            return v if -(1 << 63) <= v < (1 << 64) else None
        return wrap(v, ty)

    def _ex(self, e):
        k = e.kind
        if k == "int":
            e.val = int(e.text.replace("_", ""), 0)
            return T.LIT
        if k == "char":
            e.val = unescape(e.text[1:-1], e.line, self.mod.filename)[0]
            return T.U8
        if k == "float":
            self.err("floating point is not part of the language yet (f32/f64 are reserved)", e.line)
        if k == "str":
            e.data = unescape(e.text[1:-1], e.line, self.mod.filename)
            return T.Ptr(T.U8)
        if k == "lit":
            return T.NIL if e.text == "nil" else T.BOOL
        if k == "ident":
            if getattr(e, "sym", None) is not None:
                return self.bind(e, e.sym)
            sym = self.lookup_local(e.name)
            if sym is None:
                sym, rest = self.find(self.mod, [e.name], e.line)
                if sym is None:
                    if (e.name,) in self.mod.aliases:
                        self.err(f"module '{e.name}' used as a value", e.line)
                    self.err(f"unknown name '{e.name}'", e.line)
            return self.bind(e, sym)
        if k == "member":
            names = dotted_of(e)
            if names and not self.lookup_local(names[0]):
                sym, rest = self.find(self.mod, names, e.line)
                if sym is not None and not rest:
                    return self.bind(e, sym)
                if sym is not None and sym.kind == "type":
                    t = self.type_of(sym)
                    if t.kind == "enum" and len(rest) == 1:
                        for mname, v in t.members:
                            if mname == rest[0]:
                                e.kind, e.val = "econst", v
                                return t
                        self.err(f"enum {t.name} has no member '{rest[0]}'", e.line)
                    self.err(f"'{sym.name}' is a type, not a value", e.line)
            bt = self.ex(e.e)
            if bt.kind == "slice":
                if e.name == "len":
                    e.off = T.PTR_SIZE
                    return T.USIZE
                if e.name == "ptr":
                    e.off = 0
                    return T.Ptr(bt.of)
                self.err("a slice has the fields 'ptr' and 'len'", e.line)
            if bt.kind == "arr" and e.name == "len":
                if self.mod.edition < "2612e":
                    self.err("array '.len' requires language edition 2612e", e.line)
                e.kind, e.val = "econst", bt.n
                return T.USIZE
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
            g = self.path_symbol(e.e) if getattr(e, "targs", None) else None
            if g is not None and g.kind == "gproc":
                targs = [self.resolve_type(self.mod, node_to_type(a), e.line) for a in e.targs]
                if len(targs) != len(g.tparams):
                    self.err(f"'{g.name}' takes {len(g.tparams)} type argument(s)", e.line)
                inst = self.instantiate_proc(g, targs, e.line)
                e.kind, e.sym = "ident", inst
                return inst.fnty
            if len(e.targs) > 1 or e.idx.kind == "typeexpr":
                self.err("only generic procedures take type arguments in [...]", e.line)
            bt = self.ex(e.e)
            if bt.kind == "slice":
                if not T.is_intlike(self.ex(e.idx)):
                    self.err("index must be an integer", e.line)
                self.ensure_laid(bt.of)
                e.esize, e.slice = T.size_of(bt.of), True
                return bt.of
            bt = T.decay(bt)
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
            if e.e.kind == "ident" and e.e.sym.kind in ("local", "param"):
                e.e.sym.addr_taken = True
            return T.Ptr(t)
        if k == "un":
            t = self.ex(e.e)
            if e.op == "!":
                if not T.is_scalar(T.decay(t)):
                    self.err("'not' needs a scalar", e.line)
                return T.BOOL
            if not T.is_intlike(t) or t.kind == "enum":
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
            e.val = T.align_of(t) if getattr(e, "align", False) else T.size_of(t)
            return T.USIZE
        if k == "typeexpr":
            self.err("a type is not a value here", e.line)
        if k == "slice":
            return self.slice_expr(e)
        if k == "slit":
            return self.struct_literal(e)
        if k == "alit":
            t = self.resolve_type(self.mod, e.tsyn, e.line)
            if t.kind != "arr":
                self.err("array literal needs an array type like [3]i32", e.line)
            if len(e.elems) > t.n:
                self.err(f"too many elements for {t}", e.line)
            for x in e.elems:
                self.assignable(t.of, self.ex(x), x.line, init=x)
            e.tmp = self.new_temp(t)
            return t
        if k == "ifx":
            return self.if_expr(e)
        self.err(f"internal: unknown expression {k}", e.line)

    def slice_expr(self, e):
        bt = self.ex(e.e)
        if bt.kind not in ("arr", "slice"):
            self.err(f"cannot slice {bt}; only arrays and slices can be sliced", e.line)
        for x in (e.lo, e.hi):
            if x is not None and not T.is_intlike(self.ex(x)):
                self.err("slice bounds must be integers", x.line)
        elem = bt.of
        self.ensure_laid(elem)
        e.esize = T.size_of(elem)
        res = T.Slice(elem)
        e.tmp = self.new_temp(res)
        return res

    def foreach(self, s):
        et = self.ex(s.e)
        if et.kind not in ("arr", "slice") and not (s.e.kind == "str"):
            self.err(f"cannot iterate over {et}; use an array or slice", s.line)
        elem = T.U8 if s.e.kind == "str" else et.of
        self.ensure_laid(elem)
        s.esize = T.size_of(elem)
        s.seq = self.new_sym("local", "$seq", T.Slice(elem))
        s.seq.addr_taken = True
        s.i = self.new_sym("local", "$i", T.I64)
        self.scopes.append({})
        s.vsym = self.declare_local(s.var, elem, s.line)
        s.vsym.const = True
        s.isym = None
        if s.idx is not None:
            s.isym = self.declare_local(s.idx, T.I64, s.line)
            s.isym.const = True
        self.in_loop(lambda: (self.use(s.i, 3), self.use(s.vsym, 3),
                              self.use(s.isym, 2) if s.isym else None, self.block(s.body)), s.label)
        self.scopes.pop()

    def static_var(self, s):
        ty = self.resolve_type(self.mod, s.tsyn, s.line)
        self.ensure_laid(ty)
        self.nstatic += 1
        sym = Symbol("global", f"{self.proc.name}__static{self.nstatic}_{s.name}", self.mod,
                     node=s, ty=ty, init=None)
        if s.init is not None:
            self.global_init(sym, s)
        if s.name in self.scopes[-1]:
            self.err(f"'{s.name}' is already declared in this scope", s.line)
        self.scopes[-1][s.name] = sym

    def struct_literal(self, e):
        t = self.resolve_type(self.mod, e.tsyn, e.line)
        if t.kind != "struct":
            self.err(f"'{'.'.join(e.tsyn[1])}' is not a struct type", e.line)
        self.ensure_laid(t)
        if t.union and len(e.fields) > 1:
            self.err("a union literal initialises at most one field", e.line)
        seen = set()
        for fname, fe in e.fields:
            fld = next((f for f in t.fields if f[0] == fname), None)
            if fld is None:
                self.err(f"struct {t.name} has no field '{fname}'", fe.line)
            if fname in seen:
                self.err(f"field '{fname}' given twice", fe.line)
            seen.add(fname)
            self.assignable(fld[1], self.ex(fe), fe.line, init=fe)
        e.tmp = self.new_temp(t)
        return t

    def if_expr(self, e):
        types = []
        for c, v in e.arms:
            self.cond(c)
            types.append(self.ex(v))
        types.append(self.ex(e.els))
        first = next((t for t in types if t.kind != "nil"), types[0])
        if any(t is T.VOID or t.kind in ("arr", "struct", "slice") for t in types):
            self.err("if-expression branches must produce values", e.line)
        if all(T.is_intlike(t) and t.kind not in ("enum",) for t in types):
            res = types[0]
            for t in types[1:]:
                res = T.promote(res, t) if res is not t else res
            if all(t.kind == "bool" for t in types):
                res = T.BOOL
            return res
        for t in types:
            self.assignable(first, t, e.line)
        return first

    def hw_builtin(self, e, name):
        """Freestanding x86 intrinsics: outb(port, value), inb(port) -> u8, halt()."""
        if self.prog.target.arch not in ("x86_64", "x86"):
            self.err(f"'{name}' exists only on x86 targets ({self.prog.target.triple})", e.line)
        want = HW_BUILTINS[name]
        if len(e.args) != want:
            self.err(f"'{name}' takes {want} argument(s), got {len(e.args)}", e.line)
        for a in e.args:
            if not T.is_intlike(T.decay(self.ex(a))):
                self.err(f"'{name}' arguments must be integers", a.line)
        e.builtin = name
        return T.U8 if name == "inb" else T.VOID

    def call(self, e):
        fn = e.fn
        if fn.kind == "ident" and fn.name in HW_BUILTINS and not self.lookup_local(fn.name) \
                and fn.name not in self.mod.symbols:
            return self.hw_builtin(e, fn.name)
        if fn.kind == "ident" and fn.name == "syscall" and not self.lookup_local("syscall") \
                and "syscall" not in self.mod.symbols:
            if self.prog.target.os == "none":
                self.err("'syscall' is not available on a target without an operating system "
                         f"({self.prog.target.triple})", e.line)
            if not 1 <= len(e.args) <= 7:
                self.err("syscall takes a number and up to 6 arguments", e.line)
            for a in e.args:
                if not T.is_scalar(T.decay(self.ex(a))):
                    self.err("syscall arguments must be scalars", a.line)
            e.builtin = "syscall"
            return T.I64
        inst = self.generic_call_target(e)
        if inst is not None:
            fn.kind, fn.sym, fn.ty, fn._typed = "ident", inst, inst.fnty, True
            fn.line = e.line
        ft = self.ex(fn)
        if ft.kind != "fn":
            self.err("only procedures and procedure values can be called", e.line)
        e.direct = fn.sym if fn.kind == "ident" and getattr(fn, "sym", None) is not None \
            and fn.sym.kind == "proc" else None
        if len(e.args) != len(ft.params):
            name = e.direct.name if e.direct else "procedure value"
            self.err(f"'{name}' takes {len(ft.params)} argument(s), got {len(e.args)}", e.line)
        for a, pt in zip(e.args, ft.params):
            self.assignable(pt, self.ex(a), a.line, init=a)
            if T.is_struct_like(pt):
                a.argtmp = self.new_temp(pt)
        e.ftype = ft
        if T.is_struct_like(ft.ret):
            e.tmp = self.new_temp(ft.ret)
        return ft.ret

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
            if lt.kind in ("ptr", "nil", "fn") and rt.kind in ("ptr", "nil", "fn"):
                e.cty = T.U64
            elif lt.kind == "enum" or rt.kind == "enum":
                if lt is not rt:
                    self.err(f"cannot compare {lt} with {rt}", e.line)
                e.cty = T.promote(lt, rt)
            elif T.is_intlike(lt) and T.is_intlike(rt):
                e.cty = T.promote(lt, rt)
            else:
                self.err(f"cannot compare {lt} with {rt}", e.line)
            return T.BOOL
        if op in ("+", "-") and (lt.kind == "ptr" or rt.kind == "ptr"):
            return self.ptr_arith(e, lt, rt)
        if not (T.is_intlike(lt) and T.is_intlike(rt)) or lt.kind == "enum" or rt.kind == "enum":
            hint = " (cast enums to an integer first)" if "enum" in (lt.kind, rt.kind) else ""
            self.err(f"operator '{op}' cannot be applied to {lt} and {rt}{hint}", e.line)
        e.cty = T.promote(lt, lt) if op in ("<<", ">>") else T.promote(lt, rt)
        return e.cty

    def ptr_arith(self, e, lt, rt):
        op = e.op
        if lt.kind == "ptr" and T.is_intlike(rt) and rt.kind != "enum":
            e.pmode, p = "p+i", lt
        elif op == "+" and T.is_intlike(lt) and lt.kind != "enum" and rt.kind == "ptr":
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
