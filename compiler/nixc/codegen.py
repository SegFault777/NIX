# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""x86-64 code generator (register based).

Design
------
* Expression temporaries live in a pool of six caller-saved registers
  (r10 r11 r8 r9 rsi rdi); rax, rcx and rdx are reserved scratch registers
  (division, shifts, copies, call targets).  The most used scalar locals and
  parameters are promoted by `sema.py` into the callee-saved registers
  rbx, r12..r15 and never touch memory.
* Operands: `val()` yields an immediate, a register or an 8-byte memory
  operand that an instruction can use directly; `reg()` always yields an
  owned temporary register.  Binary operations evaluate the left operand
  into a temporary and fold the right operand into the instruction
  (`add r, imm`, `cmp r, [mem]`).  When a subtree needs more registers than
  are free (`need()`), the left value is spilled with push/pop.
* Conditions compile to fused compare-and-branch sequences.
* Addressing uses base + index*scale + displacement.
* Calling convention (NIX ABI): arguments in rdi, rsi, rdx, rcx, r8, r9, any
  further ones on the stack (right above the return address); result in rax;
  a struct result is returned through a hidden first pointer argument; a
  struct argument is passed as a pointer to a private copy.  rbx, rbp and
  r12-r15 are preserved by the callee, everything else is clobbered.
"""
from . import types as T
from .errors import NixError
from .sema import wrap
from .x64 import (BY_NAME, INVERT, JCC, R8, R9, R10, R11, RAX, RBP, RBX, RCX, RDI, RDX, RSI, RSP,
                  Mem, format_text)
from .asm import assemble
from .targets import DEFAULT as DEFAULT_TARGET
from .elf import link

POOL = [R10, R11, R8, R9, RSI, RDI]
ARGREGS = [RDI, RSI, RDX, RCX, R8, R9]
SYSREGS = [RAX, RDI, RSI, RDX, R10, R8, R9]
HW_REGS = {"outb": [RDX, RAX], "inb": [RDX], "halt": []}
WIN_IMPORTS = {"kernel32.dll": ["GetStdHandle", "WriteFile", "ReadFile", "ExitProcess", "VirtualAlloc",
                                 "VirtualFree", "GetTickCount64"]}
COMPARE = {"==", "!=", "<", "<=", ">", ">="}
CC = {"==": ("e", "e"), "!=": ("ne", "ne"), "<": ("l", "b"), "<=": ("le", "be"),
      ">": ("g", "a"), ">=": ("ge", "ae")}
SWAP = {"je": "je", "jne": "jne", "jl": "jg", "jg": "jl", "jle": "jge", "jge": "jle",
        "jb": "ja", "ja": "jb", "jbe": "jae", "jae": "jbe"}
UNROLL_LIMIT = 128


def fits32(v):
    return -(1 << 31) <= v < (1 << 31)


def pow2(v):
    return v > 0 and v & (v - 1) == 0


def mentions(e, sym):
    """Does expression/node `e` reference variable `sym`?"""
    if e.kind == "ident" and getattr(e, "sym", None) is sym:
        return True
    for v in e.__dict__.values():
        if hasattr(v, "kind") and hasattr(v, "line") and mentions(v, sym):
            return True
        if isinstance(v, (list, tuple)):
            for x in v:
                items = x if isinstance(x, tuple) else (x,)
                for y in items:
                    if hasattr(y, "kind") and hasattr(y, "line") and mentions(y, sym):
                        return True
                    if isinstance(y, list):
                        if any(hasattr(z, "kind") and mentions(z, sym) for z in y):
                            return True
    return False


def peephole(items):
    """Drop unreachable instructions after jmp/ret and jumps to the next label."""
    out, dead = [], False
    for it in items:
        if it[0] == "label":
            dead = False
            out.append(it)
        elif not dead:
            out.append(it)
            dead = it[1] in ("jmp", "ret")
    res = []
    for i, it in enumerate(out):
        if it[0] == "ins" and it[1] == "jmp":
            j = i + 1
            while j < len(out) and out[j][0] == "label":
                if out[j][1] == it[2]:
                    break
                j += 1
            else:
                j = -1
            if j != -1 and j < len(out) and out[j][0] == "label" and out[j][1] == it[2]:
                continue
        res.append(it)
    return res


class CodeGen:
    def __init__(self, program):
        self.prog = program
        self.items = []
        self.rodata = bytearray()
        self.rodata_labels = {}
        self.strings = {}
        self.data = bytearray()
        self.data_items = []          # (label, bytes | label) for the assembly text
        self.data_labels = {}
        self.data_relocs = []         # (offset, label) absolute 8-byte addresses
        self.bss = []                 # (label, size)
        self.globals_seen = set()
        self.queue = []
        self.reached = set()
        self.nlabel = 0
        self.busy = set()
        self.oob_used = False
        self.target = getattr(program, "target", None) or DEFAULT_TARGET
        self.stack_size = 65536          # freestanding targets: size of the initial stack
        self.image_base = None           # freestanding targets: load address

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

    def global_mem(self, sym, disp=0, size=8):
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
                    self.data_items.append((label, self.string(v)))
                    self.data += b"\0" * 8
                else:
                    raw = (v & ((1 << (8 * size_b)) - 1)).to_bytes(size_b, "little")
                    self.data_items.append((label, raw))
                    self.data += raw
                while len(self.data) % 8:
                    self.data += b"\0"
                    self.data_items[-1] = (label, self.data_items[-1][1]) if isinstance(
                        self.data_items[-1][1], str) else (label, bytes(self.data_items[-1][1]) + b"\0")
        return Mem(None, disp, size, label)

    # ---- registers -----------------------------------------------------
    def nfree(self):
        return len(POOL) - len(self.busy)

    def alloc(self):
        for r in POOL:
            if r not in self.busy:
                self.busy.add(r)
                return r
        raise NixError("expression too complex for the register allocator", self.line)

    def release(self, op):
        if isinstance(op, Mem):
            self.release(op.base)
            self.release(op.index)
        elif isinstance(op, type(RAX)) and op in POOL:
            self.busy.discard(op)

    @staticmethod
    def is_pool(r):
        return isinstance(r, type(RAX)) and r in POOL

    def sreg(self, sym):
        return BY_NAME[sym.reg] if sym.reg else None

    # ---- program -------------------------------------------------------
    def generate(self):
        entry = self.prog.entry.symbols["main"]
        self.line = 0
        self.label("_start")
        osname = self.target.os
        if osname == "none":
            # no loader, no kernel: set up a stack, call main, stop the processor
            self.bss.insert(0, ("__nix_stack", self.stack_size))
            self.emit("lea", RSP, Mem(None, self.stack_size, 8, "__nix_stack"))
            self.emit("zero", RDI)
            self.emit("zero", RSI)
            self.emit("call", self.proc_label(entry))
            self.label("__nix_halt")
            self.emit("cli")
            self.emit("hlt")
            self.emit("jmp", "__nix_halt")
        else:
            if osname == "windows":
                self.emit("sub", RSP, 8)       # entered with rsp = 8 (mod 16)
                # argc = 1, argv = { "", NULL }: the same shape a Linux program sees
                while len(self.data) % 8:
                    self.data += b"\0"
                self.data_labels["__nix_argv"] = len(self.data)
                self.data_relocs.append((len(self.data), self.string(b"")))
                self.data += b"\0" * 16
                self.emit("mov", RDI, 1)
                self.emit("lea", RSI, Mem(None, 0, 8, "__nix_argv"))
            else:
                self.emit("mov", RDI, Mem(RSP, 0, 8))
                self.emit("lea", RSI, Mem(RSP, 8, 8))
            self.emit("call", self.proc_label(entry))
            self.emit("mov", RDI, RAX)
            self.emit("mov", RAX, 231)           # exit_group
            self.emit_syscall()
        while self.queue:
            self.gen_proc(self.queue.pop(0))
        if self.oob_used:
            self.label("__nix_oob")
            if osname == "none":
                self.emit("jmp", "__nix_halt")
            else:
                msg = b"panic: index or slice bound out of range\n"
                self.emit("lea", RSI, Mem(None, 0, 8, self.string(msg)))
                self.emit("mov", RDX, len(msg))
                self.emit("mov", RDI, 2)
                self.emit("mov", RAX, 1)
                self.emit_syscall()
                self.emit("mov", RDI, 134)
                self.emit("mov", RAX, 231)
                self.emit_syscall()
        if osname == "windows":
            self.windows_shim()
        self.items = peephole(self.items)
        return self

    def emit_syscall(self):
        """The `syscall` intrinsic: Linux x86-64 register convention on every OS;
        on Windows it calls the translation shim."""
        if self.target.os == "windows":
            self.emit("call", "__nix_syscall")
        else:
            self.emit("syscall")

    def gen_proc(self, sym):
        node = sym.node
        self.cur, self.loops, self.cleanups = sym, [], []
        self.ret_label = self.new_label("ret")
        self.busy = set()
        self.line = node.line
        self.label(sym.label)
        self.emit("push", RBP)
        self.emit("mov", RBP, RSP)
        for r in node.saved:
            self.emit("push", BY_NAME[r])
        if node.frame:
            self.emit("sub", RSP, node.frame)
        for p in node.psyms:               # move incoming arguments to their homes
            if p.stack_arg is None:
                if p.reg:
                    self.emit("mov", self.sreg(p), ARGREGS[p.argidx])
                else:
                    self.emit("mov", Mem(RBP, p.disp, 8), ARGREGS[p.argidx])
            elif p.reg:
                self.emit("load", self.sreg(p), Mem(RBP, p.disp, 8), False)
        self.block(node.body)
        self.emit("zero", RAX)
        self.label(self.ret_label)
        if node.saved:
            self.emit("lea", RSP, Mem(RBP, -8 * len(node.saved), 8))
            for r in reversed(node.saved):
                self.emit("pop", BY_NAME[r])
        else:
            self.emit("mov", RSP, RBP)
        self.emit("pop", RBP)
        self.emit("ret")

    # ---- results -------------------------------------------------------
    def assembly_text(self):
        return format_text(self.items, self.rodata, self.rodata_labels, self.data_items,
                           None, self.bss)

    def build(self):
        """Assemble and link; returns (elf_bytes, assembled, symbol addresses)."""
        asm = assemble(self.items)
        bss_labels, off = {}, 0
        for name, size in self.bss:
            off = (off + 15) & ~15
            bss_labels[name] = off
            off += size
        if self.target.fmt == "pe":
            from .pe import link as link_pe
            image, addr = link_pe(asm, self.rodata, self.rodata_labels, self.data, self.data_relocs,
                                  self.data_labels, bss_labels, off, WIN_IMPORTS)
            return image, asm, addr
        kw = {"base": self.image_base} if self.image_base else {}
        image, addr = link(asm, self.rodata, self.rodata_labels, self.data, self.data_relocs,
                           self.data_labels, bss_labels, off, **kw)
        return image, asm, addr

    def emit_builtin(self, name):
        if name == "syscall":
            self.emit_syscall()
        elif name == "outb":
            self.emit("out_dx_al")
        elif name == "inb":
            self.emit("in_al_dx")
            self.emit("ext", "zx8", RAX)
        elif name == "halt":
            self.emit("cli")
            self.emit("hlt")

    def windows_shim(self):
        """__nix_syscall: the Linux x86-64 `syscall` interface on top of kernel32.
        Preserves every register except rax, rcx and r11, like the instruction."""
        e, L = self.emit, self.label
        imp = lambda n: Mem(None, 0, 8, "__imp_" + n)
        L("__nix_syscall")
        e("push", RBP)
        e("mov", RBP, RSP)
        for r in (RBX, RDX, RSI, RDI, R8, R9, R10):
            e("push", r)
        e("mov", RBX, RSP)                    # NIX code does not promise 16-byte alignment: align here
        e("and", RSP, -16)
        e("sub", RSP, 64)                     # 32 bytes shadow space + scratch
        e("mov", Mem(RSP, 56, 8), RDX)
        for nr, tag in ((1, "write"), (0, "read"), (231, "exit"), (60, "exit"), (9, "mmap"),
                        (11, "munmap"), (39, "getpid"), (62, "kill"), (228, "clock")):
            e("cmp", RAX, nr)
            e("je", f"__nix_sys_{tag}" if nr not in (60,) else "__nix_sys_exit")
        e("mov", RAX, -38)                    # ENOSYS
        e("jmp", "__nix_sys_done")
        for tag, fn in (("write", "WriteFile"), ("read", "ReadFile")):
            L(f"__nix_sys_{tag}")
            e("mov", RCX, -10)                # fd 0/1/2 -> STD_INPUT/OUTPUT/ERROR_HANDLE
            e("sub", RCX, RDI)
            e("call", imp("GetStdHandle"))
            e("mov", RCX, RAX)
            e("mov", RDX, RSI)
            e("mov", R8, Mem(RSP, 56, 8))
            e("lea", R9, Mem(RSP, 48, 8))
            e("mov", Mem(RSP, 32, 8), 0)
            e("mov", Mem(RSP, 48, 8), 0)
            e("call", imp(fn))
            e("ext", "zx32", RAX)
            e("test", RAX, RAX)
            e("je", f"__nix_sys_{tag}_fail")
            e("load", RAX, Mem(RSP, 48, 4), False)
            e("jmp", "__nix_sys_done")
            L(f"__nix_sys_{tag}_fail")
            e("mov", RAX, -5 if tag == "write" else 0)   # EIO / treat a failed read as end of input
            e("jmp", "__nix_sys_done")
        L("__nix_sys_exit")
        e("mov", RCX, RDI)
        e("call", imp("ExitProcess"))
        e("ud2")
        L("__nix_sys_mmap")
        e("zero", RCX)
        e("mov", RDX, RSI)
        e("mov", R8, 0x3000)                  # MEM_COMMIT | MEM_RESERVE
        e("mov", R9, 4)                       # PAGE_READWRITE
        e("call", imp("VirtualAlloc"))
        e("test", RAX, RAX)
        e("jne", "__nix_sys_done")
        e("mov", RAX, -12)                    # ENOMEM
        e("jmp", "__nix_sys_done")
        L("__nix_sys_munmap")
        e("mov", RCX, RDI)
        e("zero", RDX)
        e("mov", R8, 0x8000)                  # MEM_RELEASE
        e("call", imp("VirtualFree"))
        e("zero", RAX)
        e("jmp", "__nix_sys_done")
        L("__nix_sys_getpid")
        e("mov", RAX, 1)
        e("jmp", "__nix_sys_done")
        L("__nix_sys_kill")
        e("zero", RAX)
        e("cmp", RSI, 6)                      # SIGABRT terminates with status 134
        e("jne", "__nix_sys_done")
        e("mov", RCX, 134)
        e("call", imp("ExitProcess"))
        e("ud2")
        L("__nix_sys_clock")
        e("call", imp("GetTickCount64"))      # milliseconds -> timespec
        e("zero", RDX)
        e("mov", RCX, 1000)
        e("div", RCX)
        e("mov", Mem(RSI, 0, 8), RAX)
        e("imul3", RDX, RDX, 1000000)
        e("mov", Mem(RSI, 8, 8), RDX)
        e("zero", RAX)
        L("__nix_sys_done")
        e("mov", RSP, RBX)
        for r in (R10, R9, R8, RDI, RSI, RDX, RBX):
            e("pop", r)
        e("pop", RBP)
        e("ret")

    # ---- small helpers -------------------------------------------------
    def load_imm(self, r, v):
        if v == 0:
            self.emit("zero", r)
        else:
            self.emit("mov", r, v)

    def norm(self, r, ty):
        """Re-normalise register r to the width/signedness of type ty."""
        rt = T.rep(ty)
        if rt.kind == "int" and rt.size < 8:
            self.emit("ext", ("sx" if rt.signed else "zx") + str(rt.size * 8), r)

    def fit_reg(self, r, frm, to):
        """After moving a value of type frm into register r, convert it to type to."""
        if to.kind == "bool" and frm.kind != "bool":
            self.emit("test", r, r)
            self.emit("setne", r)
            self.emit("ext", "zx8", r)
        else:
            rf, rt = T.rep(frm), T.rep(to)
            if rt.kind == "int" and rt.size < 8 and not (rf.kind == "int" and rf is rt):
                self.norm(r, to)

    def home(self, sym, size=8):
        return Mem(RBP, sym.disp, size)

    def sym_value_mem(self, sym):
        return Mem(RBP, sym.disp, T.size_of(sym.ty))

    # ---- statements ----------------------------------------------------
    def block(self, stmts):
        mark = len(self.cleanups)
        for s in stmts:
            self.stmt(s)
        self.run_cleanups(mark)
        del self.cleanups[mark:]

    def run_cleanups(self, mark):
        """Emit deferred code / region releases registered after `mark`, newest first."""
        saved = self.cleanups
        for i in range(len(saved) - 1, mark - 1, -1):
            kind, what = saved[i]
            self.cleanups = saved[:i]
            if kind == "defer":
                for st in what.body:
                    self.stmt(st)
            else:
                self.free_region(what)
        self.cleanups = saved

    def free_region(self, sym):
        self.emit_move_from_sym(RDI, sym)
        self.emit("call", self.proc_label(self.prog.by_name["ix.mem"].symbols["arena_free"]))

    def emit_move_from_sym(self, dst, sym):
        r = self.sreg(sym)
        if r:
            self.emit("mov", dst, r)
        else:
            self.emit("load", dst, Mem(RBP, sym.disp, 8), False)

    def stmt(self, s):
        self.line = s.line
        k = s.kind
        if k == "decl":
            self.decl(s)
        elif k == "assign":
            self.assign(s)
        elif k == "expr":
            r = self.reg_or_none(s.e)
            self.release(r)
        elif k == "return":
            self.ret(s)
        elif k == "break":
            lp = self.find_loop(s.label)
            self.run_cleanups(lp[2])
            self.emit("jmp", lp[1])
        elif k == "continue":
            lp = self.find_loop(s.label)
            self.run_cleanups(lp[2])
            self.emit("jmp", lp[0])
        elif k == "if":
            end = self.new_label("endif")
            for cond, body in s.arms:
                nxt = self.new_label("else")
                self.branch(cond, nxt, False)
                self.block(body)
                if s.els is not None or cond is not s.arms[-1][0]:
                    self.emit("jmp", end)
                self.label(nxt)
            if s.els is not None:
                self.block(s.els)
            self.label(end)
        elif k == "while":
            top, cond, done = self.new_label("wbody"), self.new_label("wcond"), self.new_label("wend")
            self.emit("jmp", cond)
            self.label(top)
            self.loops.append((cond, done, len(self.cleanups), s.label))
            self.block(s.body)
            self.loops.pop()
            self.label(cond)
            self.branch(s.cond, top, True)
            self.label(done)
        elif k == "loop":
            top, done = self.new_label("loop"), self.new_label("lend")
            self.label(top)
            self.loops.append((top, done, len(self.cleanups), s.label))
            self.block(s.body)
            self.loops.pop()
            self.emit("jmp", top)
            self.label(done)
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
        assert not self.busy, f"register leak after {k} at line {s.line}: {self.busy}"

    def find_loop(self, label):
        if label is None:
            return self.loops[-1]
        return next(lp for lp in reversed(self.loops) if lp[3] == label)

    def decl(self, s):
        sym, ty = s.sym, s.rty
        if T.is_aggregate(ty):
            dest = self.home(sym, 0)
            if s.init is None:
                self.zero_mem(dest, T.size_of(ty))
            else:
                self.agg_into(s.init, dest, ty)
            return
        if s.init is None:
            self.assign_scalar_sym(sym, 0, T.LIT)
        else:
            self.assign_expr_to_sym(sym, s.init)

    def assign_scalar_sym(self, sym, v, frm):
        """Store operand v (int or Reg) of type frm into the variable sym."""
        r = self.sreg(sym)
        if r is not None:
            if isinstance(v, int):
                self.load_imm(r, wrap(v, sym.ty) if T.is_intlike(sym.ty) else v)
            elif v is not r:
                self.emit("mov", r, v)
                self.fit_reg(r, frm, sym.ty)
        else:
            self.store(self.sym_value_mem(sym), sym.ty, v)

    def assign_expr_to_sym(self, sym, e):
        """sym = e   with in-place arithmetic into promoted registers."""
        r = self.sreg(sym)
        ty = sym.ty
        if (r is not None and e.kind == "bin" and e.cv is None and e.op not in COMPARE
                and e.op not in ("&&", "||") and not getattr(e, "pmode", None)
                and T.is_scalar(e.ty) and e.ty.kind != "ptr"):
            if e.l.kind == "ident" and getattr(e.l, "sym", None) is sym:
                ob = self.val(e.r)
                self.emit_bin(e, r, ob)
                self.release(ob)
                self.fit_reg(r, e.ty, ty)
                return
            if not mentions(e.r, sym):
                oa = self.val(e.l)
                self.move_operand(r, oa)
                self.release(oa)
                ob = self.val(e.r)
                self.emit_bin(e, r, ob)
                self.release(ob)
                self.fit_reg(r, e.ty, ty)
                return
        v = self.conv_val(e, ty)
        self.assign_scalar_sym(sym, v, e.ty)
        self.release(v)

    def move_operand(self, dst, op):
        if isinstance(op, int):
            self.load_imm(dst, op)
        elif isinstance(op, Mem):
            self.emit("load", dst, op.copy(size=8), False)
        elif op is not dst:
            self.emit("mov", dst, op)

    def assign(self, s):
        lhs, lt = s.lhs, s.lhs.ty
        if T.is_aggregate(lt) and getattr(s, "convtmp", None) is not None:
            tmp = self.home(s.convtmp, 0)
            self.agg_into(s.rhs, tmp, lt)
            dest = self.addr(lhs)
            self.copy_mem(dest, tmp, T.size_of(lt))
            self.release(dest)
            return
        if T.is_aggregate(lt):
            src = self.agg_src(s.rhs)
            dest = self.addr(lhs)
            self.copy_mem(dest, src, T.size_of(lt))
            self.release(src)
            self.release(dest)
            return
        promoted = (lhs.kind == "ident" and lhs.sym.kind in ("local", "param")
                    and lhs.sym.reg)
        if promoted:
            sym = lhs.sym
            r = self.sreg(sym)
            if s.op == "=":
                self.assign_expr_to_sym(sym, s.rhs)
            else:
                ob = self.val(s.rhs)
                self.emit_bin(s.bin, r, ob)
                self.release(ob)
                self.fit_reg(r, s.bin.ty, lt)
            return
        v = self.conv_val(s.rhs, lt) if s.op == "=" else self.val(s.rhs)
        spilled = False
        if self.is_pool(v) and self.addr_need(lhs) > self.nfree():
            self.emit("push", v)
            self.release(v)
            spilled = True
        m = self.addr(lhs)
        if spilled:
            self.emit("pop", RAX)
            v = RAX
        if s.op == "=":
            self.store(m, lt, v)
        else:
            t = self.alloc()
            self.emit("load", t, m.copy(size=T.size_of(lt)), T.is_signed(lt))
            self.emit_bin(s.bin, t, v)
            self.fit_reg(t, s.bin.ty, lt)
            self.store(m, lt, t)
            self.release(t)
        self.release(v)
        self.release(m)

    def store(self, m, ty, v):
        """Store operand v (int / Reg) into memory m as type ty."""
        size = T.size_of(ty)
        m = m.copy(size=size)
        if isinstance(v, int):
            if size == 8 and not fits32(v):
                t = self.alloc()
                self.emit("mov", t, v)
                self.emit("mov", m, t)
                self.release(t)
            else:
                self.emit("mov", m, wrap(v, ty) if T.is_intlike(ty) else v)
        else:
            self.emit("mov", m, v)

    def ret(self, s):
        rt = self.cur.rtype
        if s.e is not None:
            if T.is_struct_like(rt):
                sret = self.cur.node.sret_sym
                r = self.sreg(sret)
                if r is not None:
                    dest = Mem(r, 0, 8)
                else:
                    t = self.alloc()
                    self.emit("load", t, Mem(RBP, sret.disp, 8), False)
                    dest = Mem(t, 0, 8)
                self.agg_into(s.e, dest, rt)
                self.emit_move_from_sym(RAX, sret)
                self.release(dest)
            else:
                v = self.conv_val(s.e, rt)
                self.move_operand(RAX, v)
                if not isinstance(v, int):
                    self.fit_reg(RAX, s.e.ty, rt)
                self.release(v)
        if self.cleanups:
            self.emit("push", RAX)
            self.run_cleanups(0)
            self.emit("pop", RAX)
        self.emit("jmp", self.ret_label)

    def for_loop(self, s):
        top, cont, cond, done = (self.new_label("fbody"), self.new_label("fnext"),
                                 self.new_label("fcond"), self.new_label("fend"))
        i, endsym = s.sym, s.end_sym
        self.assign_expr_to_sym(i, s.lo)
        const_end = s.hi.cv is not None and fits32(wrap(s.hi.cv, T.I64))
        if not const_end:
            self.assign_expr_to_sym(endsym, s.hi)
        self.emit("jmp", cond)
        self.label(top)
        self.loops.append((cont, done, len(self.cleanups), s.label))
        self.block(s.body)
        self.loops.pop()
        self.label(cont)
        ir = self.sreg(i)
        self.emit("add", ir if ir else Mem(RBP, i.disp, 8), 1)
        self.label(cond)
        if ir is None:
            self.emit("load", RAX, Mem(RBP, i.disp, 8), False)
            left = RAX
        else:
            left = ir
        if const_end:
            self.emit("cmp", left, wrap(s.hi.cv, T.I64))
        else:
            er = self.sreg(endsym)
            self.emit("cmp", left, er if er else Mem(RBP, endsym.disp, 8))
        self.emit("jle" if s.incl else "jl", top)
        self.label(done)

    def foreach(self, s):
        top, cont, cond, done = (self.new_label("eachbody"), self.new_label("eachnext"),
                                 self.new_label("eachcond"), self.new_label("eachend"))
        seq, isym, v = s.seq, s.i, s.vsym
        self.make_slice(s.e, self.home(seq, 0), s.esize)
        self.assign_scalar_sym(isym, 0, T.LIT)
        self.emit("jmp", cond)
        self.label(top)
        # fetch element i into the loop variable
        ri = self.sreg(isym)
        if ri is None:
            ri = self.alloc()
            self.emit("load", ri, Mem(RBP, isym.disp, 8), False)
        base = self.alloc()
        self.emit("load", base, Mem(RBP, seq.disp, 8), False)
        esz = s.esize
        if esz in (1, 2, 4, 8):
            elem = Mem(base, 0, 8, None, ri, esz)
            idx_owned = None
        else:
            idx_owned = self.alloc()
            self.emit("imul3", idx_owned, ri, esz)
            elem = Mem(base, 0, 8, None, idx_owned, 1)
        if T.is_aggregate(v.ty):
            self.copy_mem(self.home(v, 0), elem, esz)
        else:
            r = self.alloc()
            self.emit("load", r, elem.copy(size=esz), T.is_signed(v.ty))
            self.assign_scalar_sym(v, r, v.ty)
            self.release(r)
        if s.isym is not None:
            self.assign_scalar_sym(s.isym, self.sreg(isym) or ri, T.I64)
        self.release(elem)
        if ri is not self.sreg(isym):
            self.release(ri)
        self.loops.append((cont, done, len(self.cleanups), s.label))
        self.block(s.body)
        self.loops.pop()
        self.label(cont)
        ir = self.sreg(isym)
        self.emit("add", ir if ir else Mem(RBP, isym.disp, 8), 1)
        self.label(cond)
        if ir is None:
            self.emit("load", RAX, Mem(RBP, isym.disp, 8), False)
            ir = RAX
        self.emit("cmp", ir, Mem(RBP, seq.disp + 8, 8))
        self.emit("jb", top)
        self.label(done)

    def match(self, s):
        done = self.new_label("mend")
        r = self.rv(s.subject)
        labels = []
        for vals, _ in s.cases:
            lab = self.new_label("when")
            labels.append(lab)
            for v in vals:
                subj = s.subject.ty
                signed = T.is_signed(subj)

                def cmp_with(node):
                    cv = wrap(node.cv, subj) if T.is_intlike(subj) else node.cv
                    if fits32(cv):
                        self.emit("cmp", r, cv)
                    else:
                        self.emit("mov", RAX, cv)
                        self.emit("cmp", r, RAX)
                if isinstance(v, tuple):
                    skip = self.new_label("wskip")
                    cmp_with(v[1])
                    self.emit("jl" if signed else "jb", skip)
                    cmp_with(v[2])
                    self.emit("jle" if signed else "jbe", lab)
                    self.label(skip)
                else:
                    cmp_with(v)
                    self.emit("je", lab)
        self.release(r)
        els = self.new_label("melse")
        self.emit("jmp", els)
        for (vals, body), lab in zip(s.cases, labels):
            self.label(lab)
            self.block(body)
            self.emit("jmp", done)
        self.label(els)
        if s.els is not None:
            self.block(s.els)
        self.label(done)

    def region(self, s):
        sym = s.sym
        self.emit("mov", RDI, 65536)
        self.emit("call", self.proc_label(s.mem.symbols["arena_new"]))
        r = self.sreg(sym)
        self.emit("mov", r if r else Mem(RBP, sym.disp, 8), RAX)
        mark = len(self.cleanups)
        self.cleanups.append(("region", sym))
        self.block(s.body)
        self.run_cleanups(mark)
        del self.cleanups[mark:]

    # ---- aggregates ----------------------------------------------------
    def agg_src(self, e):
        """Memory operand holding the aggregate value of expression e."""
        if e.kind in ("ident", "member", "index", "deref"):
            return self.addr(e)
        return Mem(self.reg(e), 0, 8)

    def agg_into(self, e, dest, to=None):
        """Build / copy the aggregate value of e into memory dest.  `to` is the
        destination type: arrays and string literals convert to slices."""
        k = e.kind
        if to is not None and to.kind == "slice" and e.ty.kind != "slice":
            return self.make_slice(e, dest, T.size_of(to.of))
        if k == "slit":
            self.build_slit(e, dest)
        elif k == "alit":
            self.build_alit(e, dest)
        elif k == "call" and T.is_struct_like(e.ty):
            r = self.call(e, sret_dest=dest)
            self.release(r)
        else:
            src = self.agg_src(e)
            self.copy_mem(dest, src, T.size_of(e.ty))
            self.release(src)

    def store_expr(self, m, ty, e):
        if T.is_aggregate(ty):
            self.agg_into(e, m, ty)
        else:
            v = self.conv_val(e, ty)
            self.store(m, ty, v)
            self.release(v)

    def build_slit(self, e, dest):
        st = e.ty
        if len(e.fields) < len(st.fields):
            self.zero_mem(dest, st.size)
        for fname, fe in e.fields:
            _, fty, off = next(f for f in st.fields if f[0] == fname)
            self.store_expr(dest.copy(disp=dest.disp + off), fty, fe)

    def build_alit(self, e, dest):
        at = e.ty
        esz = T.size_of(at.of)
        if len(e.elems) < at.n:
            self.zero_mem(dest, T.size_of(at))
        for i, x in enumerate(e.elems):
            self.store_expr(dest.copy(disp=dest.disp + i * esz), at.of, x)

    def copy_mem(self, dst, src, size):
        if size <= UNROLL_LIMIT:
            off = 0
            for chunk in (8, 4, 2, 1):
                while size - off >= chunk:
                    self.emit("load", RAX, src.copy(disp=src.disp + off, size=chunk), False)
                    self.emit("mov", dst.copy(disp=dst.disp + off, size=chunk), RAX)
                    off += chunk
            return
        self.emit("lea", RAX, src.copy(size=8))
        self.emit("lea", RDX, dst.copy(size=8))
        self.emit("push", RSI)
        self.emit("push", RDI)
        self.emit("mov", RSI, RAX)
        self.emit("mov", RDI, RDX)
        self.emit("mov", RCX, size)
        self.emit("rep_movsb")
        self.emit("pop", RDI)
        self.emit("pop", RSI)

    def zero_mem(self, dst, size):
        if size <= UNROLL_LIMIT:
            off = 0
            for chunk in (8, 4, 2, 1):
                while size - off >= chunk:
                    self.emit("mov", dst.copy(disp=dst.disp + off, size=chunk), 0)
                    off += chunk
            return
        self.emit("lea", RDX, dst.copy(size=8))
        self.emit("push", RDI)
        self.emit("mov", RDI, RDX)
        self.emit("zero", RAX)
        self.emit("mov", RCX, size)
        self.emit("rep_stosb")
        self.emit("pop", RDI)

    # ---- register need estimation --------------------------------------
    def operand_able(self, e):
        """Can e be used as an instruction operand without a temporary?"""
        if e.cv is not None and T.is_scalar(e.ty) and e.ty.kind != "nil":
            return fits32(e.cv)
        if e.kind == "ident" and T.is_scalar(e.ty):
            s = e.sym
            if s.kind in ("local", "param"):
                return bool(s.reg) or T.size_of(e.ty) == 8
            if s.kind == "global":
                return T.size_of(e.ty) == 8
        return False

    def need(self, e):
        n = getattr(e, "_need", None)
        if n is not None:
            return n
        k = e.kind
        if e.cv is not None:
            n = 1
        elif k in ("un", "cast"):
            n = self.need(e.e)
        elif k == "bin":
            if e.op in ("&&", "||"):
                n = 1 + max(self.need(e.l), self.need(e.r))
            else:
                na, nb = self.need(e.l), self.need(e.r)
                n = na if self.operand_able(e.r) else max(na, nb + 1)
        elif k in ("index", "deref", "member"):
            n = max(1, self.addr_need(e))
        elif k == "addr":
            n = max(1, self.addr_need(e.e))
        elif k == "slice":
            n = 5
        elif k == "ifx":
            parts = [self.need(c) for c, _ in e.arms] + [self.need(v) for _, v in e.arms] + [self.need(e.els)]
            n = 1 + max(parts)
        else:
            n = 1
        e._need = n
        return n

    def addr_need(self, e):
        k = e.kind
        if k == "ident":
            return 1
        if k == "deref":
            return self.need(e.e)
        if k == "member":
            return self.addr_need(e.e) if e.e.kind in ("ident", "member", "index", "deref") else self.need(e.e)
        if k == "index":
            if getattr(e, "slice", False):
                return max(2, self.addr_need(e.e)) + (0 if e.idx.cv is not None else self.need(e.idx))
            base = (self.addr_need(e.e) if e.e.ty.kind == "arr" and e.e.kind in ("ident", "member", "index", "deref")
                    else self.need(e.e))
            if e.idx.cv is not None:
                return max(1, base)
            n = max(base, self.need(e.idx) + 1)
            return max(n, 2) if e.esize not in (1, 2, 4, 8) else n
        return self.need(e)

    # ---- operands ------------------------------------------------------
    def val(self, e):
        """Operand for e: an int immediate, a Reg (possibly a promoted variable
        - read only!), an 8-byte Mem, or an owned temporary register."""
        self.line = e.line
        if e.cv is not None and T.is_scalar(e.ty) and e.ty.kind != "nil" and fits32(e.cv):
            return e.cv
        if e.kind == "ident" and T.is_scalar(e.ty):
            s = e.sym
            if s.kind in ("local", "param"):
                if s.reg:
                    return self.sreg(s)
                if T.size_of(e.ty) == 8:
                    return Mem(RBP, s.disp, 8)
            elif s.kind == "global" and T.size_of(e.ty) == 8:
                return self.global_mem(s)
        return self.reg(e)

    def rv(self, e):
        """A register holding e's value; may be a promoted variable's register."""
        if e.kind == "ident" and T.is_scalar(e.ty) and e.sym.kind in ("local", "param") and e.sym.reg:
            return self.sreg(e.sym)
        return self.reg(e)

    def owned(self, v):
        """Make an operand into an owned temporary register."""
        if self.is_pool(v):
            return v
        r = self.alloc()
        self.move_operand(r, v)
        return r

    def conv_val(self, e, to):
        """Operand holding e converted to type `to` (int, Reg; never Mem).
        Narrowing is applied when the value is stored or moved into a register."""
        if e.cv is not None and T.is_scalar(to) and T.is_scalar(e.ty) and e.ty.kind != "nil":
            v = e.cv
            return int(bool(v)) if to.kind == "bool" else wrap(v, to) if T.is_intlike(to) else v
        v = self.val(e)
        if isinstance(v, Mem):
            r = self.alloc()
            self.emit("mov", r, v.copy(size=8))
            v = r
        if to.kind == "bool" and e.ty.kind != "bool":
            v = self.owned(v)
            self.fit_reg(v, e.ty, to)
        return v

    def operands(self, a, b):
        """Evaluate a (left) into an owned register and b into an operand.
        Spills with push/pop when the register pool would overflow."""
        if not self.operand_able(b) and max(self.need(a), self.need(b) + 1) > self.nfree():
            ra = self.reg(a)
            self.emit("push", ra)
            self.release(ra)
            rb = self.reg(b)
            self.emit("mov", RCX, rb)
            self.release(rb)
            self.emit("pop", RAX)
            return RAX, RCX
        ra = self.reg(a)
        return ra, self.val(b)

    def conv_operands(self, cty, a, ra, b, ob):
        """Convert operand values to the common type cty.  Only the unsigned
        32-bit case needs work: signed operands are sign-extended in their
        registers but must be zero-extended to compare/divide as u32."""
        if cty is not T.U32:
            return ra, ob
        if T.is_signed(a.ty) and not isinstance(ra, int):
            self.emit("ext", "zx32", ra)
        if isinstance(ob, int):
            ob = wrap(ob, T.U32)
        elif T.is_signed(b.ty):
            self.move_operand(RCX, ob)
            self.emit("ext", "zx32", RCX)
            self.release(ob)
            ob = RCX
        return ra, ob

    def fin(self, r):
        """Result register: move out of the scratch rax if needed."""
        if r is RAX:
            t = self.alloc()
            self.emit("mov", t, RAX)
            return t
        return r

    # ---- addresses -----------------------------------------------------
    def lea_mem(self, m):
        if m.label is None and m.index is None and m.disp == 0 and self.is_pool(m.base):
            return m.base
        dst = m.base if self.is_pool(m.base) else m.index if self.is_pool(m.index) else self.alloc()
        for x in (m.base, m.index):
            if x is not dst:
                self.release(x)
        self.emit("lea", dst, m.copy(size=8))
        return dst

    def load_mem(self, m, ty):
        dst = m.base if self.is_pool(m.base) else m.index if self.is_pool(m.index) else self.alloc()
        for x in (m.base, m.index):
            if x is not dst:
                self.release(x)
        self.emit("load", dst, m.copy(size=T.size_of(ty)), T.is_signed(ty))
        return dst

    def addr(self, e):
        """Memory operand designating the object e (an lvalue or aggregate value)."""
        self.line = e.line
        k = e.kind
        if k == "ident":
            s = e.sym
            if s.kind == "global":
                return self.global_mem(s)
            if s.indirect:
                r = self.sreg(s)
                if r:
                    return Mem(r, 0, 8)
                t = self.alloc()
                self.emit("load", t, Mem(RBP, s.disp, 8), False)
                return Mem(t, 0, 8)
            if s.reg:
                raise NixError(f"internal: '{s.name}' lives in a register", e.line)
            return Mem(RBP, s.disp, 8)
        if k == "deref":
            return Mem(self.rv(e.e), 0, 8)
        if k == "member":
            m = self.addr(e.e)
            return m.copy(disp=m.disp + e.off)
        if k == "index" and getattr(e, "slice", False):
            return self.slice_index(e)
        if k == "index":
            if e.e.ty.kind == "arr":
                m = self.addr(e.e)
            else:
                m = Mem(self.rv(e.e), 0, 8)
            size = e.esize
            if e.idx.cv is not None and fits32(e.idx.cv * size + m.disp):
                return m.copy(disp=m.disp + e.idx.cv * size)
            if m.index is not None or m.label:
                m = Mem(self.lea_mem(m), 0, 8)
            oi = self.rv(e.idx)
            if size in (1, 2, 4, 8):
                return m.copy(index=oi, scale=size)
            t = oi if self.is_pool(oi) else self.alloc()
            self.emit("imul3", t, oi, size)
            return m.copy(index=t, scale=1)
        return Mem(self.reg(e), 0, 8)

    # ---- expressions ---------------------------------------------------
    def reg_or_none(self, e):
        if e.kind == "call":
            return self.call(e)
        return self.reg(e)

    def reg(self, e):
        """Evaluate e into an owned temporary register."""
        self.line = e.line
        k = e.kind
        if e.cv is not None and T.is_scalar(e.ty) and e.ty.kind != "nil":
            r = self.alloc()
            self.load_imm(r, e.cv)
            return r
        if k == "ident":
            return self.reg_ident(e)
        if k == "lit":
            r = self.alloc()
            self.emit("zero", r)
            return r
        if k == "str":
            r = self.alloc()
            self.emit("lea", r, Mem(None, 0, 8, self.string(e.data)))
            return r
        if k in ("index", "deref", "member"):
            m = self.addr(e)
            return self.lea_mem(m) if T.is_aggregate(e.ty) else self.load_mem(m, e.ty)
        if k == "addr":
            return self.lea_mem(self.addr(e.e))
        if k == "call":
            return self.call(e)
        if k == "un":
            return self.unary(e)
        if k == "bin":
            return self.binary(e)
        if k == "cast":
            r = self.owned(self.val(e.e))
            self.fit_reg(r, T.decay(e.e.ty), e.ty)
            return r
        if k == "ifx":
            return self.if_expr(e)
        if k == "slice":
            self.slice_expr(e)
            r = self.alloc()
            self.emit("lea", r, Mem(RBP, e.tmp.disp, 8))
            return r
        if k in ("slit", "alit"):
            self.agg_into(e, self.home(e.tmp, 0))
            r = self.alloc()
            self.emit("lea", r, Mem(RBP, e.tmp.disp, 8))
            return r
        raise NixError(f"internal: cannot generate {k}", e.line)

    def reg_ident(self, e):
        s = e.sym
        r = self.alloc()
        if s.kind == "proc":
            self.emit("lea", r, Mem(None, 0, 8, self.proc_label(s)))
        elif s.kind == "global":
            m = self.global_mem(s)
            if T.is_aggregate(s.ty):
                self.emit("lea", r, m)
            else:
                self.emit("load", r, m.copy(size=T.size_of(s.ty)), T.is_signed(s.ty))
        elif s.indirect:
            self.emit_move_from_sym(r, s)
        elif T.is_aggregate(s.ty):
            self.emit("lea", r, Mem(RBP, s.disp, 8))
        elif s.reg:
            self.emit("mov", r, self.sreg(s))
        else:
            self.emit("load", r, Mem(RBP, s.disp, T.size_of(s.ty)), T.is_signed(s.ty))
        return r

    def unary(self, e):
        r = self.owned(self.val(e.e))
        if e.op == "!":
            self.emit("test", r, r)
            self.emit("sete", r)
            self.emit("ext", "zx8", r)
        else:
            self.emit("neg" if e.op == "-" else "not", r)
            self.norm(r, e.ty)
        return r

    def if_expr(self, e):
        r = self.alloc()
        end = self.new_label("ifx_end")
        for cond, val in e.arms:
            nxt = self.new_label("ifx_next")
            self.branch(cond, nxt, False)
            self.into(val, r, e.ty)
            self.emit("jmp", end)
            self.label(nxt)
        self.into(e.els, r, e.ty)
        self.label(end)
        return r

    def into(self, e, r, ty):
        v = self.conv_val(e, ty)
        self.move_operand(r, v)
        if not isinstance(v, int):
            self.fit_reg(r, e.ty, ty)
        self.release(v)

    def binary(self, e):
        op = e.op
        if op in ("&&", "||"):
            r = self.alloc()
            no, end = self.new_label("bfalse"), self.new_label("bend")
            self.branch(e, no, False)
            self.emit("mov", r, 1)
            self.emit("jmp", end)
            self.label(no)
            self.emit("zero", r)
            self.label(end)
            return r
        if op in COMPARE:
            ra, ob = self.operands(e.l, e.r)
            ra, ob = self.conv_operands(e.cty, e.l, ra, e.r, ob)
            self.emit("cmp", ra, ob)
            self.release(ob)
            res = self.fin(ra)
            cc = CC[op][0 if T.is_signed(e.cty) else 1]
            self.emit("set" + cc, res)
            self.emit("ext", "zx8", res)
            return res
        ra, ob = self.operands(e.l, e.r)
        self.emit_bin(e, ra, ob)
        self.release(ob)
        return self.fin(ra)

    # ---- slices --------------------------------------------------------
    def oob(self):
        self.oob_used = True
        return "__nix_oob"

    def make_slice(self, e, dest, esize):
        """Build the slice value of an array, slice or string literal into dest."""
        t = e.ty
        if t.kind == "slice":
            src = self.agg_src(e)
            self.copy_mem(dest, src, 16)
            self.release(src)
        elif e.kind == "str":
            self.emit("lea", RAX, Mem(None, 0, 8, self.string(e.data)))
            self.emit("mov", dest.copy(size=8), RAX)
            self.emit("mov", dest.copy(disp=dest.disp + 8, size=8), len(e.data))
        else:
            src = self.agg_src(e)
            self.emit("lea", RAX, src.copy(size=8))
            self.emit("mov", dest.copy(size=8), RAX)
            self.emit("mov", dest.copy(disp=dest.disp + 8, size=8), t.n)
            self.release(src)

    def slice_index(self, e):
        """Bounds-checked element address of a slice."""
        m = self.addr(e.e)
        size = e.esize
        lenm = m.copy(disp=m.disp + 8, size=8)
        if e.idx.cv is not None and fits32(e.idx.cv * size) and e.idx.cv >= 0:
            self.emit("cmp", lenm, e.idx.cv)
            self.emit("jbe", self.oob())
            ptr = self.load_mem(m, T.U64)
            return Mem(ptr, e.idx.cv * size, 8)
        oi = self.rv(e.idx)
        self.emit("cmp", oi, lenm)
        self.emit("jae", self.oob())
        ptr = self.load_mem(m, T.U64)
        if size in (1, 2, 4, 8):
            return Mem(ptr, 0, 8, None, oi, size)
        t = oi if self.is_pool(oi) else self.alloc()
        self.emit("imul3", t, oi, size)
        return Mem(ptr, 0, 8, None, t, 1)

    def slice_expr(self, e):
        """x[lo..hi] / x[lo..=hi] / x[..] into the node's temporary."""
        base = e.e
        m = self.agg_src(base)
        arr = base.ty.kind == "arr"
        rlo = self.reg(e.lo) if e.lo is not None else None
        if e.hi is not None:
            rhi = self.reg(e.hi)
            if e.incl:
                self.emit("add", rhi, 1)
        elif arr:
            rhi = self.alloc()
            self.load_imm(rhi, base.ty.n)
        else:
            rhi = self.alloc()
            self.emit("load", rhi, m.copy(disp=m.disp + 8, size=8), False)
        if e.hi is not None:                       # hi <= len
            if arr:
                self.emit("cmp", rhi, base.ty.n) if fits32(base.ty.n) else None
            else:
                self.emit("cmp", rhi, m.copy(disp=m.disp + 8, size=8))
            self.emit("ja", self.oob())
        if rlo is not None:                        # lo <= hi
            self.emit("cmp", rlo, rhi)
            self.emit("ja", self.oob())
        if arr:
            self.emit("lea", RAX, m.copy(size=8))
        else:
            self.emit("load", RAX, m.copy(size=8), False)
        if rlo is not None:
            if e.esize == 1:
                self.emit("add", RAX, rlo)
            else:
                self.emit("imul3", RCX, rlo, e.esize)
                self.emit("add", RAX, RCX)
            self.emit("sub", rhi, rlo)
        dest = self.home(e.tmp, 0)
        self.emit("mov", dest.copy(size=8), RAX)
        self.emit("mov", dest.copy(disp=dest.disp + 8, size=8), rhi)
        for r in (rlo, rhi):
            if r is not None:
                self.release(r)
        self.release(m)

    # ---- arithmetic ----------------------------------------------------
    def emit_bin(self, e, ra, ob):
        """ra = ra <op> ob  for arithmetic node e (ints and pointer arithmetic)."""
        op = e.op
        pm = getattr(e, "pmode", None)
        if pm == "p+i":
            sz = e.psize
            if isinstance(ob, int):
                d = ob * sz
                if fits32(d):
                    self.emit("sub" if op == "-" else "add", ra, d)
                    return
                ob = self.owned(ob)
            if isinstance(ob, Mem):
                self.emit("load", RCX, ob.copy(size=8), False)
                ob = RCX
            if sz == 1:
                self.emit("sub" if op == "-" else "add", ra, ob)
            elif op == "+" and sz in (2, 4, 8):
                self.emit("lea", ra, Mem(ra, 0, 8, None, ob, sz))
            else:
                self.emit("imul3", RCX, ob, sz)
                self.emit("sub" if op == "-" else "add", ra, RCX)
            return
        if pm == "i+p":
            if e.psize != 1:
                self.emit("imul3", ra, ra, e.psize)
            self.emit("add", ra, ob)
            return
        if pm == "p-p":
            self.emit("sub", ra, ob)
            sz = e.psize
            if sz > 1:
                if pow2(sz):
                    self.emit("sari", ra, sz.bit_length() - 1)
                else:
                    self.emit("mov", RAX, ra)
                    self.emit("cqo")
                    self.emit("mov", RCX, sz)
                    self.emit("idiv", RCX)
                    self.emit("mov", ra, RAX)
            return
        cty = e.cty
        signed = T.is_signed(cty)
        if isinstance(ob, int) and not fits32(ob):
            ob = self.owned(ob)
        if op in ("+", "-", "&", "|", "^"):
            self.emit({"+": "add", "-": "sub", "&": "and", "|": "or", "^": "xor"}[op], ra, ob)
        elif op == "*":
            if isinstance(ob, int):
                if ob == 1:
                    pass
                elif pow2(ob):
                    self.emit("shli", ra, ob.bit_length() - 1)
                else:
                    self.emit("imul3", ra, ra, ob)
            else:
                self.emit("imul", ra, ob)
        elif op in ("/", "%"):
            ra, ob = self.conv_operands(cty, e.l, ra, e.r, ob)
            self.divide(op, ra, ob, signed)
        elif op in ("<<", ">>"):
            name = "shl" if op == "<<" else ("sar" if signed else "shr")
            if isinstance(ob, int):
                self.emit(name + "i", ra, ob & 63)
            else:
                if isinstance(ob, Mem):
                    self.emit("load", RCX, ob.copy(size=8), False)
                elif ob is not RCX:
                    self.emit("mov", RCX, ob)
                self.emit(name, ra)
        self.norm(ra, e.ty)

    def divide(self, op, ra, ob, signed):
        if isinstance(ob, int) and pow2(ob) and ob.bit_length() - 1 <= 30:
            k = ob.bit_length() - 1
            if not signed:
                if op == "/":
                    if k:
                        self.emit("shri", ra, k)
                else:
                    self.emit("and", ra, ob - 1)
                return
            if op == "/":
                if k:
                    self.emit("mov", RAX, ra)
                    self.emit("sari", RAX, 63)
                    self.emit("and", RAX, ob - 1)
                    self.emit("add", ra, RAX)
                    self.emit("sari", ra, k)
                return
        if isinstance(ob, int):
            self.emit("mov", RCX, ob)
            ob = RCX
        if ra is not RAX:
            self.emit("mov", RAX, ra)
        if signed:
            self.emit("cqo")
            self.emit("idiv", ob)
        else:
            self.emit("zero", RDX)
            self.emit("div", ob)
        src = RAX if op == "/" else RDX
        if ra is not src:
            self.emit("mov", ra, src)

    # ---- branches ------------------------------------------------------
    def branch(self, e, target, when):
        """Jump to `target` if the truth value of e equals `when`."""
        self.line = e.line
        if e.cv is not None and e.ty.kind != "nil":
            if bool(e.cv) == when:
                self.emit("jmp", target)
            return
        k = e.kind
        if k == "bin" and e.op in COMPARE:
            a, b = e.l, e.r
            jc = "j" + CC[e.op][0 if T.is_signed(e.cty) else 1]
            if a.cv is not None and b.cv is None:
                a, b, jc = b, a, SWAP[jc]
            ra, ob = self.operands(a, b)
            ra, ob = self.conv_operands(e.cty, a, ra, b, ob)
            if isinstance(ob, int) and ob == 0 and jc in ("je", "jne"):
                self.emit("test", ra, ra)
            else:
                self.emit("cmp", ra, ob)
            self.release(ra)
            self.release(ob)
            self.emit(jc if when else INVERT[jc], target)
        elif k == "bin" and e.op == "&&":
            if when:
                skip = self.new_label("skip")
                self.branch(e.l, skip, False)
                self.branch(e.r, target, True)
                self.label(skip)
            else:
                self.branch(e.l, target, False)
                self.branch(e.r, target, False)
        elif k == "bin" and e.op == "||":
            if when:
                self.branch(e.l, target, True)
                self.branch(e.r, target, True)
            else:
                skip = self.new_label("skip")
                self.branch(e.l, skip, True)
                self.branch(e.r, target, False)
                self.label(skip)
        elif k == "un" and e.op == "!":
            self.branch(e.e, target, not when)
        else:
            v = self.val(e)
            if isinstance(v, Mem):
                self.emit("cmp", v.copy(size=8), 0)
            else:
                self.emit("test", v, v)
            self.release(v)
            self.emit("jne" if when else "je", target)

    # ---- calls ---------------------------------------------------------
    def call(self, e, sret_dest=None):
        self.line = e.line
        bname = getattr(e, "builtin", None)
        builtin = bname is not None
        if builtin:
            ptys = [T.I64] * len(e.args)
            regs = HW_REGS.get(bname, SYSREGS)
            sret = False
        else:
            ft = e.ftype
            ptys = list(ft.params)
            regs = ARGREGS
            sret = T.is_struct_like(ft.ret)
        indirect = not builtin and e.direct is None
        live = [r for r in POOL if r in self.busy]
        for r in live:
            self.emit("push", r)
        self.busy -= set(live)

        # actions: ('arg', index, node|None, ptype, kind, payload)
        entries = []                     # (kind, payload, type) in argument order
        pushed = []                      # argument register indexes pushed in order
        late = []                        # (reg index, kind, payload, type)
        npush = 0

        if indirect:
            f = self.reg(e.fn)
            self.emit("push", f)
            self.release(f)
        total = len(e.args) + (1 if sret else 0)
        if (indirect and total > 6) or (builtin and total > len(regs)):
            raise NixError("too many arguments for this call", e.line)
        nstack = max(0, total - len(regs)) if not builtin else 0
        if nstack:
            self.emit("sub", RSP, 8 * nstack)

        idx = 0
        if sret:
            dest = sret_dest if sret_dest is not None else self.home(e.tmp, 0)
            if self.is_pool_mem(dest):
                self.emit("lea", RAX, dest.copy(size=8))
                self.emit("push", RAX)
                pushed.append(0)
                npush += 1
            else:
                late.append((0, "lea", dest, None))
            idx = 1
        # find the last complex argument (evaluated straight into its register)
        kinds = [self.classify(a, pt) for a, pt in zip(e.args, ptys)]
        last_complex = max((i for i, k in enumerate(kinds) if k == "complex"), default=-1)
        for i, (a, pt) in enumerate(zip(e.args, ptys)):
            ai = idx + i
            kind = kinds[i]
            if T.is_struct_like(pt):
                tmp = self.home(a.argtmp, 0)
                self.agg_into(a, tmp, pt)
                late.append((ai, "lea", tmp, None))
                continue
            if ai >= len(regs):                       # stack argument
                v = self.conv_val(a, pt)
                if isinstance(v, int) and not fits32(v):
                    t = self.alloc()
                    self.emit("mov", t, v)
                    v = t
                self.emit("mov", Mem(RSP, 8 * npush + 8 * (ai - len(regs)), 8), v)
                self.release(v)
                continue
            if kind == "imm":
                late.append((ai, "imm", a, pt))
            elif kind == "reg":
                late.append((ai, "reg", a, pt))
            elif kind == "lea":
                late.append((ai, "lea", self.static_mem(a), None))
            elif i == last_complex:
                v = self.conv_val(a, pt)
                self.move_operand(regs[ai], v)
                if not isinstance(v, int):
                    self.fit_reg(regs[ai], a.ty, pt)
                self.release(v)
            else:
                v = self.conv_val(a, pt)
                v = self.owned(v)
                self.emit("push", v)
                self.release(v)
                pushed.append(ai)
                npush += 1
        for ai in reversed(pushed):
            self.emit("pop", regs[ai])
        for ai, kind, payload, pt in late:
            r = regs[ai]
            if kind == "imm":
                v = self.conv_val(payload, pt)
                self.load_imm(r, v)
            elif kind == "reg":
                v = self.conv_val(payload, pt)
                self.emit("mov", r, v)
                self.fit_reg(r, payload.ty, pt)
            else:
                self.emit("lea", r, payload.copy(size=8))
        if builtin:
            self.emit_builtin(bname)
        elif indirect:
            self.emit("pop", RAX)
            self.emit("call", RAX)
        else:
            self.emit("call", self.proc_label(e.direct))
        if nstack:
            self.emit("add", RSP, 8 * nstack)
        for r in reversed(live):
            self.emit("pop", r)
        self.busy |= set(live)
        if bname in ("outb", "halt") or (not builtin and ft.ret is T.VOID):
            return None
        res = self.alloc()
        self.emit("mov", res, RAX)
        return res

    @staticmethod
    def is_pool_mem(m):
        return (m.base in POOL) or (m.index in POOL if m.index is not None else False)

    def classify(self, a, pt):
        """imm / reg / lea can be placed into the argument register at the very
        end; everything else is evaluated (in order) when its turn comes."""
        if T.is_struct_like(pt):
            return "complex"
        if a.cv is not None and T.is_scalar(a.ty) and T.is_scalar(pt) and a.ty.kind != "nil":
            return "imm"
        if (a.kind == "ident" and a.sym.kind in ("local", "param") and a.sym.reg
                and T.is_scalar(a.ty) and not (pt.kind == "bool" and a.ty.kind != "bool")):
            return "reg"
        if self.static_mem(a) is not None:
            return "lea"
        return "complex"

    def static_mem(self, a):
        """Memory operand whose address is a link-time/frame constant, or None."""
        if a.kind == "str":
            return Mem(None, 0, 8, self.string(a.data))
        if a.kind == "ident":
            s = a.sym
            if s.kind == "proc":
                return Mem(None, 0, 8, self.proc_label(s))
            if s.kind == "global" and T.is_aggregate(s.ty):
                return self.global_mem(s)
            if s.kind == "local" and T.is_aggregate(s.ty) and not s.indirect:
                return Mem(RBP, s.disp, 8)
        if a.kind == "addr" and a.e.kind == "ident":
            s = a.e.sym
            if s.kind == "global":
                return self.global_mem(s)
            if s.kind in ("local", "param") and not s.reg and not s.indirect:
                return Mem(RBP, s.disp, 8)
        return None

