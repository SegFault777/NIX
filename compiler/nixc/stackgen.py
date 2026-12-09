# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Portable code generator: typed AST -> operations of a stack machine.

Every scalar value is one 64-bit *cell* on an evaluation stack, always held in
the canonical extension of its type (sign extended for signed integers, zero
extended otherwise), exactly like the registers of the x86-64 backend.
Aggregates (structs, unions, arrays, slices) are handled by address.
The operations are implemented by a `Machine` (see mach_a64.py, mach_x86.py)
that emits the instructions of one architecture; everything that depends on
NIX semantics lives here, so all machines behave the same.

Calling convention of these backends: arguments are pushed left to right,
the caller removes them; the result is returned in the machine's return
register(s); structures are returned through a hidden first argument.
"""
from . import types as T
from .errors import NixError
from .sema import wrap
from .targets import LINUX_I386, LINUX_AARCH64

COMPARE = {"==", "!=", "<", "<=", ">", ">="}
CMP_NAMES = {"==": "eq", "!=": "ne", "<": "lt", "<=": "le", ">": "gt", ">=": "ge"}
ARITH = {"+": "add", "-": "sub", "*": "mul", "&": "and", "|": "or", "^": "xor", "<<": "shl"}


class StackGen:
    def __init__(self, prog, machine):
        self.prog = prog
        self.m = machine
        self.target = prog.target
        self.ptr = self.target.ptr_size
        self.rodata, self.rodata_labels, self.strings = bytearray(), {}, {}
        self.data, self.data_labels, self.data_relocs = bytearray(), {}, []
        self.bss = []
        self.globals_seen = set()
        self.queue, self.reached = [], set()
        self.nlabel = 0
        self.oob_used = False
        self.loops, self.cleanups = [], []
        self.cur = None
        self.ret_label = None
        self.stack_size = 65536
        self.image_base = None

    # ---- bookkeeping -----------------------------------------------------
    def new_label(self, hint="L"):
        self.nlabel += 1
        return f".{hint}{self.nlabel}"

    def string(self, data):
        if data not in self.strings:
            name = f"str_{len(self.strings)}"
            self.strings[data] = name
            self.rodata_labels[name] = len(self.rodata)
            self.rodata += data + b"\0"
        return self.strings[data]

    def proc_label(self, sym):
        if sym.label not in self.reached:
            self.reached.add(sym.label)
            self.queue.append(sym)
        return sym.label

    def global_label(self, sym):
        label = sym.label
        if label not in self.globals_seen:
            self.globals_seen.add(label)
            size_b = max(T.size_of(sym.ty), 1)
            if sym.init is None:
                self.bss.append((label, size_b))
            else:
                self.data_labels[label] = len(self.data)
                kind, v = sym.init
                if kind == "str":
                    self.data_relocs.append((len(self.data), self.string(v)))
                    self.data += b"\0" * self.ptr
                else:
                    self.data += (v & ((1 << (8 * size_b)) - 1)).to_bytes(size_b, "little")
                while len(self.data) % 8:
                    self.data += b"\0"
        return label

    def oob(self):
        self.oob_used = True
        return "__nix_oob"

    # ---- program ---------------------------------------------------------
    def generate(self):
        main = self.prog.entry.symbols["main"]
        self.m.entry(self.proc_label(main), len(main.ptypes))
        while self.queue:
            self.gen_proc(self.queue.pop(0))
        if self.oob_used:
            msg = b"panic: index or slice bound out of range\n"
            self.m.label("__nix_oob")
            self.m.panic_stub(self.string(msg), len(msg), self.sysno(1), self.sysno(231))
        self.m.finish()
        return self

    def sysno(self, linux_x64):
        table = LINUX_I386 if self.target.arch == "x86" else LINUX_AARCH64
        if linux_x64 not in table:
            raise NixError(f"system call {linux_x64} is not available on {self.target.triple}", 0, "<syscall>")
        return table[linux_x64]

    def gen_proc(self, sym):
        m, node = self.m, sym.node
        self.cur = sym
        self.loops, self.cleanups = [], []
        self.ret_label = self.new_label("ret")
        m.label(sym.label)
        m.prologue(node.frame)
        self.block(node.body)
        m.zero_ret()
        m.label(self.ret_label)
        m.epilogue()
        assert m.depth == 0, f"unbalanced stack in {sym.name}: {m.depth}"

    # ---- statements --------------------------------------------------------
    def block(self, stmts):
        mark = len(self.cleanups)
        for s in stmts:
            self.stmt(s)
        self.run_cleanups(mark)
        del self.cleanups[mark:]

    def run_cleanups(self, mark):
        saved = self.cleanups
        for i in range(len(saved) - 1, mark - 1, -1):
            kind, what = saved[i]
            self.cleanups = saved[:i]
            if kind == "defer":
                for st in what.body:
                    self.stmt(st)
            else:
                self.m.push_local_addr(what.disp)
                self.m.load(self.ptr, False)
                self.m.call_label(self.proc_label(self.prog.by_name["ix.mem"].symbols["arena_free"]), 1)
        self.cleanups = saved

    def find_loop(self, label):
        if label is None:
            return self.loops[-1]
        return next(lp for lp in reversed(self.loops) if lp[3] == label)

    def stmt(self, s):
        m = self.m
        k = s.kind
        depth = m.depth
        if k == "decl":
            self.decl(s)
        elif k == "assign":
            self.assign(s)
        elif k == "expr":
            if self.expr_value(s.e):
                m.drop()
        elif k == "return":
            self.ret(s)
        elif k in ("break", "continue"):
            lp = self.find_loop(s.label)
            self.run_cleanups(lp[2])
            m.jmp(lp[1] if k == "break" else lp[0])
        elif k == "if":
            end = self.new_label("endif")
            for cond, body in s.arms:
                nxt = self.new_label("else")
                self.branch(cond, nxt, False)
                self.block(body)
                if s.els is not None or cond is not s.arms[-1][0]:
                    m.jmp(end)
                m.label(nxt)
            if s.els is not None:
                self.block(s.els)
            m.label(end)
        elif k == "while":
            top, cond, done = self.new_label("wbody"), self.new_label("wcond"), self.new_label("wend")
            m.jmp(cond)
            m.label(top)
            self.loops.append((cond, done, len(self.cleanups), s.label))
            self.block(s.body)
            self.loops.pop()
            m.label(cond)
            self.branch(s.cond, top, True)
            m.label(done)
        elif k == "loop":
            top, done = self.new_label("loop"), self.new_label("lend")
            m.label(top)
            self.loops.append((top, done, len(self.cleanups), s.label))
            self.block(s.body)
            self.loops.pop()
            m.jmp(top)
            m.label(done)
        elif k == "for":
            self.for_loop(s)
        elif k == "foreach":
            self.foreach(s)
        elif k == "match":
            self.match(s)
        elif k == "region":
            self.region(s)
        elif k == "defer":
            self.cleanups.append(("defer", s))
        assert m.depth == depth, f"stack leak after {k} at line {s.line}: {m.depth - depth}"

    def expr_value(self, e):
        """Evaluate for side effects; True if a cell was pushed."""
        if e.kind == "call":
            return self.call(e)
        self.ex(e)
        return True

    def store_sym(self, sym, value_fn):
        """sym = <value pushed by value_fn> (a scalar already of sym's type)."""
        self.m.push_local_addr(sym.disp)
        value_fn()
        self.m.store(T.size_of(sym.ty))

    def decl(self, s):
        sym, ty = s.sym, s.rty
        m = self.m
        if T.is_aggregate(ty):
            dest = lambda: m.push_local_addr(sym.disp)
            if s.init is None:
                dest()
                m.memzero(T.size_of(ty))
            else:
                self.into(s.init, dest, ty)
            return
        if s.init is None:
            self.store_sym(sym, lambda: m.push_imm(0))
        else:
            self.store_sym(sym, lambda: (self.ex(s.init), self.conv(s.init.ty, ty)))

    def assign(self, s):
        m = self.m
        lhs, lt = s.lhs, s.lhs.ty
        if T.is_aggregate(lt):
            size = T.size_of(lt)
            if getattr(s, "convtmp", None) is not None:
                tmp = s.convtmp
                self.into(s.rhs, lambda: m.push_local_addr(tmp.disp), lt)
                m.push_local_addr(tmp.disp)
            else:
                self.agg_src(s.rhs)
            self.addr(lhs)
            m.swap()                                # [dst src] with src on top
            m.memcpy(size)
            return
        if s.op == "=":
            self.ex(s.rhs)
            self.conv(s.rhs.ty, lt)
            self.addr(lhs)
            m.swap()
            m.store(T.size_of(lt))
            return
        b = s.bin
        self.addr(lhs)                              # [a]
        m.dup()
        m.load(T.size_of(lt), T.is_signed(lt))      # [cur a]
        self.operand_fix(lhs.ty, b)
        self.ex(s.rhs)
        self.operand_fix(s.rhs.ty, b)
        self.arith(b)
        self.conv(b.ty, lt)
        m.store(T.size_of(lt))

    def ret(self, s):
        m = self.m
        rt = self.cur.rtype
        if s.e is not None:
            if T.is_struct_like(rt):
                sret = self.cur.node.sret_sym
                dest = lambda: (m.push_local_addr(sret.disp), m.load(self.ptr, False))
                self.into(s.e, dest, rt)
                dest()
            else:
                self.ex(s.e)
                self.conv(s.e.ty, rt)
        else:
            m.push_imm(0)
        if self.cleanups:
            self.run_cleanups(0)                    # the result stays on the stack meanwhile
        m.pop_ret()
        m.jmp(self.ret_label)

    def for_loop(self, s):
        m = self.m
        top, cont, cond, done = (self.new_label("fbody"), self.new_label("fnext"),
                                 self.new_label("fcond"), self.new_label("fend"))
        i, endsym = s.sym, s.end_sym
        self.store_sym(i, lambda: (self.ex(s.lo), self.conv(s.lo.ty, i.ty)))
        self.store_sym(endsym, lambda: (self.ex(s.hi), self.conv(s.hi.ty, endsym.ty)))
        m.jmp(cond)
        m.label(top)
        self.loops.append((cont, done, len(self.cleanups), s.label))
        self.block(s.body)
        self.loops.pop()
        m.label(cont)
        m.push_local_addr(i.disp)
        m.dup()
        m.load(T.size_of(i.ty), T.is_signed(i.ty))
        m.push_imm(1)
        m.binop("add")
        m.store(T.size_of(i.ty))
        m.label(cond)
        for sym in (i, endsym):
            m.push_local_addr(sym.disp)
            m.load(T.size_of(sym.ty), T.is_signed(sym.ty))
        m.cmp("le" if s.incl else "lt")
        m.jnz(top)
        m.label(done)

    def foreach(self, s):
        m = self.m
        top, cont, cond, done = (self.new_label("eachbody"), self.new_label("eachnext"),
                                 self.new_label("eachcond"), self.new_label("eachend"))
        seq, idx, v = s.seq, s.i, s.vsym
        P = self.ptr
        self.into(s.e, lambda: m.push_local_addr(seq.disp), seq.ty)
        self.store_sym(idx, lambda: m.push_imm(0))
        m.jmp(cond)
        m.label(top)
        # element address -> v (or the user's index variable)
        m.push_local_addr(seq.disp)
        m.load(P, False)
        m.push_local_addr(idx.disp)
        m.load(T.size_of(idx.ty), False)
        if s.esize != 1:
            m.push_imm(s.esize)
            m.binop("mul")
        m.binop("add")                              # [elem]
        if T.is_aggregate(v.ty):
            m.push_local_addr(v.disp)
            m.swap()
            m.memcpy(s.esize)
        else:
            m.load(T.size_of(v.ty), T.is_signed(v.ty))
            m.push_local_addr(v.disp)
            m.swap()
            m.store(T.size_of(v.ty))
        if s.isym is not None:
            self.store_sym(s.isym, lambda: (m.push_local_addr(idx.disp), m.load(T.size_of(idx.ty), False)))
        self.loops.append((cont, done, len(self.cleanups), s.label))
        self.block(s.body)
        self.loops.pop()
        m.label(cont)
        m.push_local_addr(idx.disp)
        m.dup()
        m.load(T.size_of(idx.ty), False)
        m.push_imm(1)
        m.binop("add")
        m.store(T.size_of(idx.ty))
        m.label(cond)
        m.push_local_addr(idx.disp)
        m.load(T.size_of(idx.ty), False)
        m.push_local_addr(seq.disp)
        m.push_imm(P)
        m.binop("add")
        m.load(P, False)
        m.cmp("ltu")
        m.jnz(top)
        m.label(done)

    def match(self, s):
        m = self.m
        done, els = self.new_label("mend"), self.new_label("melse")
        subj = s.subject.ty
        signed = T.is_signed(subj)
        self.ex(s.subject)
        labels = []

        def imm(node):
            return wrap(node.cv, subj) if T.is_intlike(subj) else node.cv
        for vals, _ in s.cases:
            lab = self.new_label("when")
            labels.append(lab)
            for v in vals:
                if isinstance(v, tuple):
                    skip = self.new_label("wskip")
                    m.dup()
                    m.push_imm(imm(v[1]))
                    m.cmp("lt" if signed else "ltu")
                    m.jnz(skip)
                    m.dup()
                    m.push_imm(imm(v[2]))
                    m.cmp("le" if signed else "leu")
                    m.jnz(lab)
                    m.label(skip)
                else:
                    m.dup()
                    m.push_imm(imm(v))
                    m.cmp("eq")
                    m.jnz(lab)
        m.drop()
        m.jmp(els)
        for (vals, body), lab in zip(s.cases, labels):
            m.label(lab)
            m.adjust_depth(+1)                      # reached with the subject still on the stack
            m.drop()
            self.block(body)
            m.jmp(done)
        m.label(els)
        if s.els is not None:
            self.block(s.els)
        m.label(done)

    def region(self, s):
        m = self.m
        sym = s.sym
        m.push_imm(65536)
        m.call_label(self.proc_label(s.mem.symbols["arena_new"]), 1)
        m.push_ret()
        m.push_local_addr(sym.disp)
        m.swap()
        m.store(self.ptr)
        mark = len(self.cleanups)
        self.cleanups.append(("region", sym))
        self.block(s.body)
        self.run_cleanups(mark)
        del self.cleanups[mark:]

    # ---- aggregates ---------------------------------------------------------
    def agg_src(self, e):
        """Push the address holding the aggregate value of e."""
        if e.kind in ("ident", "member", "index", "deref"):
            self.addr(e)
        else:
            self.ex(e)

    def at(self, destfn, off):
        def f():
            destfn()
            if off:
                self.m.push_imm(off)
                self.m.binop("add")
        return f

    def store_expr(self, destfn, ty, e):
        m = self.m
        if T.is_aggregate(ty):
            self.into(e, destfn, ty)
            return
        destfn()
        self.ex(e)
        self.conv(e.ty, ty)
        m.store(T.size_of(ty))

    def store_word(self, destfn, off, valuefn, size):
        self.at(destfn, off)()
        valuefn()
        self.m.store(size)

    def into(self, e, destfn, to=None):
        """Build / copy the aggregate value of e into the memory at destfn()."""
        m = self.m
        P = self.ptr
        if to is not None and to.kind == "slice" and e.ty.kind != "slice":
            self.make_slice(e, destfn)
            return
        k = e.kind
        if k == "slit":
            ty = e.ty
            if len(e.fields) < len(ty.fields):
                destfn()
                m.memzero(T.size_of(ty))
            offs = {n: (t, o) for n, t, o in ty.fields}
            for fname, fe in e.fields:
                fty, off = offs[fname]
                self.store_expr(self.at(destfn, off), fty, fe)
        elif k == "alit":
            et = e.ty.of
            es = T.size_of(et)
            if len(e.elems) < e.ty.n:
                destfn()
                m.memzero(T.size_of(e.ty))
            for i, el in enumerate(e.elems):
                self.store_expr(self.at(destfn, i * es), et, el)
        elif k == "call" and T.is_struct_like(e.ty) and getattr(e, "builtin", None) is None:
            self.call(e, sret_dest=destfn)
            m.drop()
        else:
            self.agg_src(e)
            destfn()
            m.swap()
            m.memcpy(T.size_of(e.ty))

    def make_slice(self, e, destfn):
        m = self.m
        P = self.ptr
        t = e.ty
        if t.kind == "slice":
            self.agg_src(e)
            destfn()
            m.swap()
            m.memcpy(2 * P)
        elif e.kind == "str":
            self.store_word(destfn, 0, lambda: m.push_label_addr(self.string(e.data)), P)
            self.store_word(destfn, P, lambda: m.push_imm(len(e.data)), P)
        else:                                        # array
            self.store_word(destfn, 0, lambda: self.agg_src(e), P)
            self.store_word(destfn, P, lambda: m.push_imm(t.n), P)

    # ---- addresses -----------------------------------------------------------
    def addr(self, e):
        m = self.m
        k = e.kind
        if k == "ident":
            s = e.sym
            if s.kind == "global":
                m.push_label_addr(self.global_label(s))
            elif getattr(s, "indirect", False):
                m.push_local_addr(s.disp)
                m.load(self.ptr, False)
            else:
                m.push_local_addr(s.disp)
        elif k == "deref":
            self.ex(e.e)
        elif k == "member":
            self.addr(e.e)
            if e.off:
                m.push_imm(e.off)
                m.binop("add")
        elif k == "index":
            if getattr(e, "slice", False):
                self.slice_index(e)
                return
            esz = T.size_of(e.ty)
            if e.e.ty.kind == "arr":
                self.addr(e.e)
            else:
                self.ex(e.e)
            self.ex(e.idx)
            if esz != 1:
                m.push_imm(esz)
                m.binop("mul")
            m.binop("add")
        else:
            self.ex(e)

    def slice_index(self, e):
        m, P = self.m, self.ptr
        self.addr(e.e)                              # [S]
        self.ex(e.idx)                              # [i S]
        m.pick(0)
        m.pick(2)                                   # [S i i S]
        m.push_imm(P)
        m.binop("add")
        m.load(P, False)                            # [len i i S]
        m.cmp("geu")
        m.jnz(self.oob())                           # [i S]
        esz = T.size_of(e.ty)
        if esz != 1:
            m.push_imm(esz)
            m.binop("mul")
        m.swap()
        m.load(P, False)                            # [P i*es]
        m.binop("add")

    def slice_expr(self, e):
        m, P = self.m, self.ptr
        base = e.e
        esz = e.esize
        if base.ty.kind == "arr":
            self.agg_src(base)                      # [P]
            m.push_imm(base.ty.n)                   # [L P]
        else:
            self.agg_src(base)                      # [S]
            m.dup()
            m.load(P, False)                        # [P S]
            m.swap()
            m.push_imm(P)
            m.binop("add")
            m.load(P, False)                        # [L P]
        if e.hi is not None:
            self.ex(e.hi)
            if e.incl:
                m.push_imm(1)
                m.binop("add")                      # [H L P]
            m.pick(0)
            m.pick(2)
            m.cmp("gtu")
            m.jnz(self.oob())                       # H > L -> out of range
        else:
            m.pick(0)                               # [H L P] with H = L
        if e.lo is not None:
            self.ex(e.lo)                           # [lo H L P]
            m.pick(0)
            m.pick(2)
            m.cmp("gtu")
            m.jnz(self.oob())                       # lo > H -> out of range
        else:
            m.push_imm(0)
        disp = e.tmp.disp
        m.push_local_addr(disp)
        m.push_imm(P)
        m.binop("add")                              # [da lo H L P]
        m.pick(2)
        m.pick(2)                                   # [lo H da lo H L P]
        m.binop("sub")
        m.store(P)                                  # len = H - lo      [lo H L P]
        m.push_local_addr(disp)                     # [da lo H L P]
        m.pick(4)                                   # [P da lo H L P]
        m.pick(2)                                   # [lo P da lo H L P]
        if esz != 1:
            m.push_imm(esz)
            m.binop("mul")
        m.binop("add")
        m.store(P)                                  # ptr = P + lo*esize   [lo H L P]
        for _ in range(4):
            m.drop()

    # ---- conversions -------------------------------------------------------------
    def conv(self, frm, to):
        """Make the top cell (canonical for `frm`) canonical for `to`."""
        m = self.m
        rt, rf = T.rep(to), T.rep(T.decay(frm))
        if rt.kind == "bool" and rf.kind != "bool":
            m.lnot()
            m.lnot()
        elif rt.kind == "int" and rt.size < 8 and rt is not rf:
            m.ext(rt.size, rt.signed)
        elif rt.kind in ("ptr", "fn") and self.ptr < 8 and rf.kind not in ("ptr", "fn"):
            m.ext(self.ptr, False)

    def operand_fix(self, side_ty, e):
        """Operands of an operation of type e.cty: signed values used as u32 need zero extension."""
        cty = getattr(e, "cty", None)
        if cty is None:
            return
        c = T.rep(cty)
        st = T.rep(T.decay(side_ty))
        if c.kind == "int" and c.size == 4 and not c.signed and st.kind == "int" and st.signed:
            self.m.ext(4, False)

    # ---- expressions ----------------------------------------------------------------
    def ex(self, e):
        m = self.m
        k = e.kind
        ty = e.ty
        if e.cv is not None and T.is_scalar(ty) and ty.kind != "nil":
            m.push_imm(e.cv)
            return
        if k == "ident":
            s = e.sym
            if s.kind == "proc":
                m.push_label_addr(self.proc_label(s))
                return
            self.addr(e)
            if not T.is_aggregate(s.ty) and not getattr(s, "indirect", False):
                m.load(T.size_of(s.ty), T.is_signed(s.ty))
            return
        if k == "lit":
            m.push_imm(0)                           # nil
        elif k == "str":
            m.push_label_addr(self.string(e.data))
        elif k in ("index", "deref", "member"):
            self.addr(e)
            if not T.is_aggregate(ty):
                m.load(T.size_of(ty), T.is_signed(ty))
        elif k == "addr":
            self.addr(e.e)
        elif k == "call":
            if not self.call(e):
                raise NixError("a call without a value is used as an expression", e.line, "<codegen>")
        elif k == "un":
            self.ex(e.e)
            {"!": m.lnot, "-": m.neg, "~": m.not_}[e.op]()
            self.norm(ty)
        elif k == "bin":
            self.binary(e)
        elif k == "cast":
            self.ex(e.e)
            self.conv(T.decay(e.e.ty), ty)
        elif k == "ifx":
            end = self.new_label("ifx")
            for cond, val in e.arms:
                nxt = self.new_label("ifxe")
                self.branch(cond, nxt, False)
                self.ex(val)
                self.conv(val.ty, ty)
                m.adjust_depth(-1)
                m.jmp(end)
                m.label(nxt)
            self.ex(e.els)
            self.conv(e.els.ty, ty)
            m.label(end)
        elif k == "slice":
            self.slice_expr(e)
            m.push_local_addr(e.tmp.disp)
        elif k in ("slit", "alit"):
            self.into(e, lambda: m.push_local_addr(e.tmp.disp))
            m.push_local_addr(e.tmp.disp)
        else:
            raise NixError(f"cannot generate code for '{k}'", e.line, "<codegen>")

    def norm(self, ty):
        r = T.rep(ty)
        if r.kind == "int" and r.size < 8:
            self.m.ext(r.size, r.signed)
        elif r.kind in ("ptr", "fn") and self.ptr < 8:
            self.m.ext(self.ptr, False)

    def binary(self, e):
        m = self.m
        op = e.op
        if op in ("&&", "||") or op in COMPARE:
            if op in COMPARE:
                cty = e.cty
                self.ex(e.l)
                self.operand_fix(e.l.ty, e)
                self.ex(e.r)
                self.operand_fix(e.r.ty, e)
                cc = CMP_NAMES[op]
                if cc not in ("eq", "ne") and not T.is_signed(cty):
                    cc += "u"
                m.cmp(cc)
                return
            yes, end = self.new_label("t"), self.new_label("e")
            self.branch(e, yes, True)
            m.push_imm(0)
            m.adjust_depth(-1)
            m.jmp(end)
            m.label(yes)
            m.push_imm(1)
            m.label(end)
            return
        pm = getattr(e, "pmode", None)
        self.ex(e.l)
        if not pm:
            self.operand_fix(e.l.ty, e)
        if pm == "i+p":
            self.scale(e.psize)
        self.ex(e.r)
        if not pm:
            self.operand_fix(e.r.ty, e)
        if pm in ("p+i", "p-i"):
            self.scale(e.psize)
        self.arith(e)

    def scale(self, size):
        if size != 1:
            self.m.push_imm(size)
            self.m.binop("mul")

    def arith(self, e):
        """Apply the operator of node e to the two cells on the stack."""
        m = self.m
        op = e.op
        pm = getattr(e, "pmode", None)
        if op in ARITH:
            m.binop(ARITH[op])
        elif op == ">>":
            m.binop("sar" if T.is_signed(e.cty) else "shr")
        elif op in ("/", "%"):
            m.divop(op, T.is_signed(e.cty))
        else:
            raise NixError(f"operator {op} is not supported", e.line, "<codegen>")
        if pm == "p-p":
            if e.psize != 1:
                m.push_imm(e.psize)
                m.divop("/", True)
            return
        if pm:
            self.norm(e.ty)
            return
        self.norm(e.ty)

    def branch(self, e, target, when):
        """Jump to target when e evaluates to `when`."""
        m = self.m
        if e.cv is not None:
            if bool(e.cv) == when:
                m.jmp(target)
            return
        if e.kind == "un" and e.op == "!":
            return self.branch(e.e, target, not when)
        if e.kind == "bin" and e.op == "&&":
            if when:
                skip = self.new_label("and")
                self.branch(e.l, skip, False)
                self.branch(e.r, target, True)
                m.label(skip)
            else:
                self.branch(e.l, target, False)
                self.branch(e.r, target, False)
            return
        if e.kind == "bin" and e.op == "||":
            if when:
                self.branch(e.l, target, True)
                self.branch(e.r, target, True)
            else:
                skip = self.new_label("or")
                self.branch(e.l, skip, True)
                self.branch(e.r, target, False)
                m.label(skip)
            return
        self.ex(e)
        (m.jnz if when else m.jz)(target)

    # ---- calls --------------------------------------------------------------------------
    def call(self, e, sret_dest=None):
        """Emit a call; returns True when it leaves a result cell on the stack."""
        m = self.m
        bname = getattr(e, "builtin", None)
        if bname == "syscall":
            return self.syscall(e)
        if bname is not None:
            return self.hw_builtin(e, bname)
        ft = e.ftype
        sret = T.is_struct_like(ft.ret)
        indirect = e.direct is None
        if indirect:
            self.ex(e.fn)
        nargs = len(e.args) + (1 if sret else 0)
        if sret:
            if sret_dest is not None:
                sret_dest()
            else:
                m.push_local_addr(e.tmp.disp)
        for a, pt in zip(e.args, ft.params):
            if T.is_struct_like(pt):
                tmp = a.argtmp
                self.into(a, lambda tmp=tmp: m.push_local_addr(tmp.disp), pt)
                m.push_local_addr(tmp.disp)
            else:
                self.ex(a)
                self.conv(a.ty, pt)
        if indirect:
            m.call_indirect(nargs)
        else:
            m.call_label(self.proc_label(e.direct), nargs)
        if ft.ret is T.VOID:
            return False
        m.push_ret()
        return True

    def syscall(self, e):
        nr = e.args[0].cv
        if nr is None:
            raise NixError("the system call number must be a constant on this target", e.line, "<syscall>")
        for a in e.args[1:]:
            self.ex(a)
        self.m.syscall(self.sysno(wrap(nr, T.I64)), len(e.args) - 1)
        return True

    def hw_builtin(self, e, name):
        for a in e.args:
            self.ex(a)
        self.m.hw(name)
        return name == "inb"
