# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""x86-64 code generator.

Strategy: a simple stack machine.  Every expression leaves its value in RAX
(integers sign- or zero-extended to 64 bits according to their type;
structs and arrays are represented by their address).  Binary operations
push the left operand, evaluate the right one into RAX, and combine.

Calling convention (NIX ABI): the caller pushes the arguments left to right
(8 bytes each), executes `call`, then pops them; the callee finds argument i
at [rbp + 16 + 8*(n-1-i)] and returns its result in RAX.  There are no
callee-saved registers.  `_start` calls `main` and exits with its result.
"""
from . import types as T
from .errors import NixError
from .x64 import (R8, R9, R10, RAX, RBP, RCX, RDI, RDX, RSI, RSP, Mem,
                  format_text)
from .asm import assemble
from .elf import link

SETCC_S = {"==": "sete", "!=": "setne", "<": "setl", "<=": "setle", ">": "setg", ">=": "setge"}
SETCC_U = {"==": "sete", "!=": "setne", "<": "setb", "<=": "setbe", ">": "seta", ">=": "setae"}
SYSCALL_REGS = [RAX, RDI, RSI, RDX, R10, R8, R9]


def ext_kind(ty):
    return ("sx" if ty.signed else "zx") + str(ty.size * 8)


class CodeGen:
    def __init__(self, program):
        self.prog = program
        self.items = []
        self.rodata = bytearray()
        self.rodata_labels = {}
        self.strings = {}
        self.bss = []                 # (label, size)
        self.bss_seen = set()
        self.queue = []
        self.reached = set()
        self.nlabel = 0

    # ---- emission helpers ---------------------------------------------
    def emit(self, op, *args):
        self.items.append(("ins", op, *args))

    def label(self, name):
        self.items.append(("label", name))

    def new_label(self, hint):
        self.nlabel += 1
        return f".L{self.nlabel}_{hint}"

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
        if sym.label not in self.bss_seen:
            self.bss_seen.add(sym.label)
            self.bss.append((sym.label, max(T.size_of(sym.ty), 1)))
        return sym.label

    # ---- program -------------------------------------------------------
    def generate(self):
        entry = self.prog.entry.symbols["main"]
        self.label("_start")
        self.emit("mov", RAX, Mem(RSP, 0, 8))
        self.emit("lea", RCX, Mem(RSP, 8, 8))
        if entry.ptypes:
            self.emit("push", RAX)
            self.emit("push", RCX)
        self.emit("call", self.proc_label(entry))
        if entry.ptypes:
            self.emit("add", RSP, 16)
        self.emit("mov", RDI, RAX)
        self.emit("mov", RAX, 231)           # exit_group
        self.emit("syscall")
        while self.queue:
            self.gen_proc(self.queue.pop(0))
        return self

    def gen_proc(self, sym):
        self.cur, self.loops, self.regions = sym, [], []
        self.ret_label = self.new_label("ret")
        self.label(sym.label)
        self.emit("push", RBP)
        self.emit("mov", RBP, RSP)
        if sym.node.frame:
            self.emit("sub", RSP, sym.node.frame)
        self.block(sym.node.body)
        self.emit("xor", RAX, RAX)
        self.label(self.ret_label)
        self.emit("mov", RSP, RBP)
        self.emit("pop", RBP)
        self.emit("ret")

    # ---- results -------------------------------------------------------
    def assembly_text(self):
        return format_text(self.items, self.rodata, self.rodata_labels, self.bss)

    def build(self):
        """Assemble and link; returns (elf_bytes, assembled, symbol addresses)."""
        asm = assemble(self.items)
        bss_labels, off = {}, 0
        for name, size in self.bss:
            off = (off + 15) & ~15
            bss_labels[name] = off
            off += size
        image, addr = link(asm, self.rodata, self.rodata_labels, bss_labels, off)
        return image, asm, addr

    # ---- statements ----------------------------------------------------
    def block(self, stmts):
        for s in stmts:
            self.stmt(s)

    def stmt(self, s):
        k = s.kind
        if k == "decl":
            self.decl(s)
        elif k == "assign":
            self.assign(s)
        elif k == "expr":
            self.expr(s.e)
        elif k == "return":
            self.ret(s)
        elif k == "break":
            self.unwind_regions(self.loops[-1][2])
            self.emit("jmp", self.loops[-1][1])
        elif k == "continue":
            self.unwind_regions(self.loops[-1][2])
            self.emit("jmp", self.loops[-1][0])
        elif k == "if":
            end = self.new_label("endif")
            for cond, body in s.arms:
                nxt = self.new_label("else")
                self.cond_jump(cond, nxt)
                self.block(body)
                self.emit("jmp", end)
                self.label(nxt)
            if s.els is not None:
                self.block(s.els)
            self.label(end)
        elif k == "while":
            top, done = self.new_label("while"), self.new_label("wend")
            self.label(top)
            self.cond_jump(s.cond, done)
            self.loops.append((top, done, len(self.regions)))
            self.block(s.body)
            self.loops.pop()
            self.emit("jmp", top)
            self.label(done)
        elif k == "for":
            self.for_loop(s)
        elif k == "region":
            self.region(s)

    def local_mem(self, off, size=8):
        return Mem(RBP, -off, size)

    def decl(self, s):
        ty = s.rty
        if s.init is None:
            self.zero_slot(s.sym.off, ty)
            return
        self.expr(s.init)
        self.coerce(s.init.ty, ty)
        self.store_local(s.sym.off, ty)

    def zero_slot(self, off, ty):
        size = T.size_of(ty)
        if T.is_aggregate(ty):
            self.emit("lea", RDI, self.local_mem(off))
            self.emit("mov", RCX, size)
            self.emit("xor", RAX, RAX)
            self.emit("rep_stosb")
        else:
            self.emit("xor", RAX, RAX)
            self.emit("mov", self.local_mem(off, size), RAX)

    def store_local(self, off, ty):
        """Store RAX (or the struct whose address is in RAX) into a local slot."""
        if T.is_aggregate(ty):
            self.emit("lea", RCX, self.local_mem(off))
            self.copy_aggregate(ty)
        else:
            self.emit("mov", self.local_mem(off, T.size_of(ty)), RAX)

    def copy_aggregate(self, ty):
        """Copy the aggregate at address RAX to address RCX."""
        self.emit("mov", RSI, RAX)
        self.emit("mov", RDI, RCX)
        self.emit("mov", RCX, T.size_of(ty))
        self.emit("rep_movsb")

    def assign(self, s):
        lt = s.lhs.ty
        self.addr(s.lhs)
        self.emit("push", RAX)
        if s.op == "=":
            self.expr(s.rhs)
            self.coerce(s.rhs.ty, lt)
        else:
            self.load(lt)
            self.emit("push", RAX)
            self.expr(s.rhs)
            self.emit("mov", RCX, RAX)
            self.emit("pop", RAX)
            self.binop(s.bin)
            self.coerce(s.bin.ty, lt)
        self.emit("pop", RCX)
        self.store(lt)

    def store(self, ty):
        """Store RAX into the address in RCX."""
        if T.is_aggregate(ty):
            self.copy_aggregate(ty)
        else:
            self.emit("mov", Mem(RCX, 0, T.size_of(ty)), RAX)

    def ret(self, s):
        if s.e is not None:
            self.expr(s.e)
            self.coerce(s.e.ty, self.cur.rtype)
        if self.regions:
            self.emit("push", RAX)
            self.unwind_regions(0)
            self.emit("pop", RAX)
        self.emit("jmp", self.ret_label)

    def unwind_regions(self, depth):
        for off, sym in reversed(self.regions[depth:]):
            self.emit("load", RAX, self.local_mem(off), False)
            self.emit("push", RAX)
            self.emit("call", self.proc_label(self.free_sym))
            self.emit("add", RSP, 8)

    def for_loop(self, s):
        top, cont, done = self.new_label("for"), self.new_label("fnext"), self.new_label("fend")
        i, end = s.sym.off, s.end_off
        self.expr(s.lo)
        self.emit("mov", self.local_mem(i), RAX)
        self.expr(s.hi)
        self.emit("mov", self.local_mem(end), RAX)
        self.label(top)
        self.emit("load", RAX, self.local_mem(i), False)
        self.emit("load", RCX, self.local_mem(end), False)
        self.emit("cmp", RAX, RCX)
        self.emit("jge", done)
        self.loops.append((cont, done, len(self.regions)))
        self.block(s.body)
        self.loops.pop()
        self.label(cont)
        self.emit("load", RAX, self.local_mem(i), False)
        self.emit("add", RAX, 1)
        self.emit("mov", self.local_mem(i), RAX)
        self.emit("jmp", top)
        self.label(done)

    def region(self, s):
        mem = s.mem.symbols
        self.free_sym = mem["arena_free"]
        self.emit("mov", RAX, 65536)
        self.emit("push", RAX)
        self.emit("call", self.proc_label(mem["arena_new"]))
        self.emit("add", RSP, 8)
        self.emit("mov", self.local_mem(s.sym.off), RAX)
        self.regions.append((s.sym.off, s.sym))
        self.block(s.body)
        self.regions.pop()
        self.unwind_regions_one(s.sym.off)

    def unwind_regions_one(self, off):
        self.emit("load", RAX, self.local_mem(off), False)
        self.emit("push", RAX)
        self.emit("call", self.proc_label(self.free_sym))
        self.emit("add", RSP, 8)

    # ---- conversions and memory access --------------------------------
    def norm(self, ty):
        """Re-normalise RAX to the width/signedness of integer type ty."""
        if ty.kind == "int" and ty.size < 8:
            self.emit("ext", ext_kind(ty), RAX)

    def coerce(self, frm, to):
        if to.kind == "int" and to is not frm:
            self.norm(to)
        elif to.kind == "bool" and frm.kind != "bool":
            self.emit("test", RAX, RAX)
            self.emit("setne")
            self.emit("ext", "zx8", RAX)

    def load(self, ty):
        """RAX holds an address; replace by the value of type ty."""
        if T.is_aggregate(ty):
            return
        size = T.size_of(ty)
        self.emit("load", RAX, Mem(RAX, 0, size), ty.kind == "int" and ty.signed)

    def cond_jump(self, e, false_label):
        self.expr(e)
        self.emit("test", RAX, RAX)
        self.emit("je", false_label)

    # ---- addresses -----------------------------------------------------
    def addr(self, e):
        k = e.kind
        if k == "ident":
            s = e.sym
            if s.kind == "local":
                self.emit("lea", RAX, self.local_mem(s.off))
            elif s.kind == "param":
                self.emit("lea", RAX, Mem(RBP, s.off, 8))
            elif s.kind == "global":
                self.emit("lea", RAX, Mem(None, 0, 8, self.global_label(s)))
            else:
                raise NixError("cannot take the address of this name", e.line)
        elif k == "deref":
            self.expr(e.e)
        elif k == "index":
            self.expr(e.e)
            self.emit("push", RAX)
            self.expr(e.idx)
            self.scale(RAX, e.esize)
            self.emit("pop", RCX)
            self.emit("add", RAX, RCX)
        elif k == "member":
            self.addr(e.e)
            if e.off:
                self.emit("add", RAX, e.off)
        else:
            raise NixError("not an lvalue", e.line)

    def scale(self, reg, size):
        if size != 1:
            self.emit("mov", RDX, size)
            self.emit("imul", reg, RDX)

    # ---- expressions ---------------------------------------------------
    def expr(self, e):
        k = e.kind
        if k == "int":
            self.emit("mov", RAX, e.val)
        elif k == "char":
            self.emit("mov", RAX, e.val)
        elif k == "str":
            self.emit("lea", RAX, Mem(None, 0, 8, self.string(e.data)))
        elif k == "lit":
            self.emit("mov", RAX, 1 if e.text == "true" else 0)
        elif k == "ident":
            self.ident(e)
        elif k in ("index", "deref", "member"):
            self.addr(e)
            self.load(e.ty)
        elif k == "addr":
            self.addr(e.e)
        elif k == "call":
            self.call(e)
        elif k == "un":
            self.unary(e)
        elif k == "bin":
            self.binary(e)
        elif k == "cast":
            self.expr(e.e)
            self.coerce(T.decay(e.e.ty), e.ty)
        elif k == "sizeof":
            self.emit("mov", RAX, e.val)
        else:
            raise NixError(f"internal: cannot generate {k}", e.line)

    def ident(self, e):
        s = e.sym
        if s.kind == "const":
            self.emit("mov", RAX, s.value)
        elif s.kind in ("local", "param"):
            if T.is_aggregate(s.ty):
                self.addr(e)
            else:
                m = self.local_mem(s.off, T.size_of(s.ty)) if s.kind == "local" \
                    else Mem(RBP, s.off, T.size_of(s.ty))
                self.emit("load", RAX, m, s.ty.kind == "int" and s.ty.signed)
        elif s.kind == "global":
            self.addr(e)
            self.load(s.ty)
        else:
            raise NixError(f"'{s.name}' is not a value", e.line)

    def call(self, e):
        if getattr(e, "builtin", None) == "syscall":
            for a in e.args:
                self.expr(a)
                self.emit("push", RAX)
            for i in reversed(range(len(e.args))):
                self.emit("pop", SYSCALL_REGS[i])
            self.emit("syscall")
            return
        sym = e.sym
        for a, pt in zip(e.args, sym.ptypes):
            self.expr(a)
            self.coerce(T.decay(a.ty), pt)
            self.emit("push", RAX)
        self.emit("call", self.proc_label(sym))
        if e.args:
            self.emit("add", RSP, 8 * len(e.args))

    def unary(self, e):
        self.expr(e.e)
        if e.op == "!":
            self.emit("test", RAX, RAX)
            self.emit("sete")
            self.emit("ext", "zx8", RAX)
        else:
            self.emit("neg" if e.op == "-" else "not", RAX)
            self.norm(e.ty)

    def binary(self, e):
        op = e.op
        if op in ("&&", "||"):
            short, end = self.new_label("sc"), self.new_label("scend")
            self.expr(e.l)
            self.emit("test", RAX, RAX)
            self.emit("je" if op == "&&" else "jne", short)
            self.expr(e.r)
            self.emit("test", RAX, RAX)
            self.emit("setne")
            self.emit("ext", "zx8", RAX)
            self.emit("jmp", end)
            self.label(short)
            self.emit("mov", RAX, 0 if op == "&&" else 1)
            self.label(end)
            return
        self.expr(e.l)
        self.emit("push", RAX)
        self.expr(e.r)
        self.emit("mov", RCX, RAX)
        self.emit("pop", RAX)
        self.binop(e)

    def binop(self, e):
        """RAX = left, RCX = right  ->  RAX = result."""
        op = e.op
        if op in SETCC_S:
            cty = e.cty
            unsigned = cty.kind == "int" and not cty.signed or cty.kind in ("ptr", "nil")
            self.emit("cmp", RAX, RCX)
            self.emit((SETCC_U if unsigned else SETCC_S)[op])
            self.emit("ext", "zx8", RAX)
            return
        mode = getattr(e, "pmode", None)
        if mode == "p+i" or mode == "i+p":
            self.scale(RCX if mode == "p+i" else RAX, e.psize)
            self.emit("sub" if op == "-" else "add", RAX, RCX)
            return
        if mode == "p-p":
            self.emit("sub", RAX, RCX)
            if e.psize != 1:
                self.emit("cqo")
                self.emit("mov", RCX, e.psize)
                self.emit("idiv", RCX)
            return
        cty = e.cty
        if op == "+":
            self.emit("add", RAX, RCX)
        elif op == "-":
            self.emit("sub", RAX, RCX)
        elif op == "*":
            self.emit("imul", RAX, RCX)
        elif op in ("/", "%"):
            if cty.kind == "int" and not cty.signed:
                self.emit("xor", RDX, RDX)
                self.emit("div", RCX)
            else:
                self.emit("cqo")
                self.emit("idiv", RCX)
            if op == "%":
                self.emit("mov", RAX, RDX)
        elif op == "&":
            self.emit("and", RAX, RCX)
        elif op == "|":
            self.emit("or", RAX, RCX)
        elif op == "^":
            self.emit("xor", RAX, RCX)
        elif op == "<<":
            self.emit("shl", RAX)
        elif op == ">>":
            self.emit("sar" if cty.kind == "lit" or cty.signed else "shr", RAX)
        self.norm(e.ty)
