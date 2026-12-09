# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""AArch64 machine: instruction encoders and the stack-machine operations.

Cells occupy 16-byte stack slots so that `sp` stays 16-byte aligned (Linux
enables stack alignment checking for user space).  x29 is the frame pointer,
x0-x3 are scratch registers, x8 holds the system call number.
"""
import struct

from .machine import Machine

SP = 31
XZR = 31
COND = {"eq": 0, "ne": 1, "hs": 2, "lo": 3, "hi": 8, "ls": 9, "ge": 10, "lt": 11, "gt": 12, "le": 13}
CMP_COND = {"eq": "eq", "ne": "ne", "lt": "lt", "le": "le", "gt": "gt", "ge": "ge",
            "ltu": "lo", "leu": "ls", "gtu": "hi", "geu": "hs"}
ALU = {"add": 0x8B000000, "sub": 0xCB000000, "and": 0x8A000000, "or": 0xAA000000, "xor": 0xCA000000}
VAR = {"mul": 0x9B007C00, "shl": 0x9AC02000, "shr": 0x9AC02400, "sar": 0x9AC02800,
       "sdiv": 0x9AC00C00, "udiv": 0x9AC00800}


class A64(Machine):
    name = "aarch64"
    e_machine = 0xB7
    elf_bits = 64
    default_base = 0x400000

    # ---- encoders -----------------------------------------------------------------
    def i(self, w):
        self.code += struct.pack("<I", w & 0xFFFFFFFF)

    def mov_imm(self, rd, v):
        v &= (1 << 64) - 1
        chunks = [(v >> s) & 0xFFFF for s in (0, 16, 32, 48)]
        first = True
        for n, c in enumerate(chunks):
            if c == 0 and not (n == 3 and first):
                continue
            base = 0xD2800000 if first else 0xF2800000
            self.i(base | (n << 21) | (c << 5) | rd)
            first = False
        if first:
            self.i(0xD2800000 | rd)

    def alu(self, op, rd, rn, rm):
        self.i(ALU[op] | (rm << 16) | (rn << 5) | rd)

    def var(self, op, rd, rn, rm):
        self.i(VAR[op] | (rm << 16) | (rn << 5) | rd)

    def mov(self, rd, rm):
        self.i(0xAA0003E0 | (rm << 16) | rd)

    def ldr_sp(self, rt, off):                   # ldr xt, [sp, #off]
        self.i(0xF9400000 | ((off // 8) << 10) | (SP << 5) | rt)

    def str_sp(self, rt, off):
        self.i(0xF9000000 | ((off // 8) << 10) | (SP << 5) | rt)

    def push(self, rt=0):                        # str xt, [sp, #-16]!
        self.i(0xF81F0C00 | (SP << 5) | rt)
        self.depth += 1

    def pop(self, rt=0):                         # ldr xt, [sp], #16
        self.i(0xF8410400 | (SP << 5) | rt)
        self.depth -= 1

    def sp_add(self, n):
        while n > 0:
            c = min(n, 4080)
            self.i(0x910003FF | (c << 10))
            n -= c

    def sp_sub(self, n):
        while n > 0:
            c = min(n, 4080)
            self.i(0xD10003FF | (c << 10))
            n -= c

    def branch_to(self, label, kind, base):
        self.fixup(label, kind)
        self.i(base)

    # ---- stack operations ------------------------------------------------------------
    def push_imm(self, v):
        self.mov_imm(0, v)
        self.push()

    def push_local_addr(self, disp):
        if -4095 <= disp <= 4095:
            if disp >= 0:
                self.i(0x91000000 | (disp << 10) | (29 << 5) | 0)
            else:
                self.i(0xD1000000 | (-disp << 10) | (29 << 5) | 0)
        else:
            self.mov_imm(1, disp)
            self.alu("add", 0, 29, 1)
        self.push()

    def push_label_addr(self, label):
        for n in range(4):
            self.fixup(label, "mov64", n)
            self.i((0xD2800000 if n == 0 else 0xF2800000) | (n << 21))
        self.push()

    def load(self, size, signed):
        self.ldr_sp(0, 0)
        enc = {(1, False): 0x39400000, (2, False): 0x79400000, (4, False): 0xB9400000, (8, False): 0xF9400000,
               (1, True): 0x39800000, (2, True): 0x79800000, (4, True): 0xB9800000, (8, True): 0xF9400000}[(size, signed)]
        self.i(enc)                              # ldr*  x0, [x0]
        self.str_sp(0, 0)

    def store(self, size):
        self.ldr_sp(0, 0)                        # value
        self.ldr_sp(1, 16)                       # address
        enc = {1: 0x39000000, 2: 0x79000000, 4: 0xB9000000, 8: 0xF9000000}[size]
        self.i(enc | (1 << 5) | 0)
        self.sp_add(32)
        self.depth -= 2

    def binop(self, op):
        self.ldr_sp(1, 0)
        self.ldr_sp(0, 16)
        if op in ALU:
            self.alu(op, 0, 0, 1)
        else:
            self.var(op, 0, 0, 1)
        self.sp_add(16)
        self.depth -= 1
        self.str_sp(0, 0)

    def divop(self, op, signed):
        self.ldr_sp(1, 0)
        self.ldr_sp(0, 16)
        self.var("sdiv" if signed else "udiv", 2, 0, 1)
        if op == "/":
            self.mov(0, 2)
        else:                                    # msub x0, x2, x1, x0
            self.i(0x9B008000 | (1 << 16) | (0 << 10) | (2 << 5) | 0)
        self.sp_add(16)
        self.depth -= 1
        self.str_sp(0, 0)

    def cmp(self, cc):
        self.ldr_sp(1, 0)
        self.ldr_sp(0, 16)
        self.i(0xEB00001F | (1 << 16) | (0 << 5))          # cmp x0, x1
        cond = COND[CMP_COND[cc]]
        self.i(0x9A9F07E0 | ((cond ^ 1) << 12) | 0)         # cset x0, cond
        self.sp_add(16)
        self.depth -= 1
        self.str_sp(0, 0)

    def neg(self):
        self.ldr_sp(0, 0)
        self.i(0xCB0003E0 | (0 << 16) | 0)
        self.str_sp(0, 0)

    def not_(self):
        self.ldr_sp(0, 0)
        self.i(0xAA2003E0 | (0 << 16) | 0)
        self.str_sp(0, 0)

    def lnot(self):
        self.ldr_sp(0, 0)
        self.i(0xF100001F | (0 << 10) | (0 << 5))           # cmp x0, #0
        self.i(0x9A9F07E0 | ((COND["eq"] ^ 1) << 12) | 0)   # cset x0, eq
        self.str_sp(0, 0)

    def ext(self, size, signed):
        self.ldr_sp(0, 0)
        w = {(1, True): 0x93401C00, (2, True): 0x93403C00, (4, True): 0x93407C00,
             (1, False): 0x53001C00, (2, False): 0x53003C00, (4, False): 0x2A0003E0}[(size, signed)]
        self.i(w)
        self.str_sp(0, 0)

    def dup(self):
        self.pick(0)

    def pick(self, k):
        self.ldr_sp(0, 16 * k)
        self.push()

    def drop(self):
        self.sp_add(16)
        self.depth -= 1

    def swap(self):
        self.ldr_sp(0, 0)
        self.ldr_sp(1, 16)
        self.str_sp(1, 0)
        self.str_sp(0, 16)

    # ---- control flow --------------------------------------------------------------------
    def jmp(self, label):
        self.branch_to(label, "b26", 0x14000000)

    def jz(self, label):
        self.pop()
        self.branch_to(label, "cb19", 0xB4000000)           # cbz x0

    def jnz(self, label):
        self.pop()
        self.branch_to(label, "cb19", 0xB5000000)           # cbnz x0

    def call_label(self, label, nargs):
        self.branch_to(label, "b26", 0x94000000)            # bl
        self.sp_add(16 * nargs)
        self.depth -= nargs

    def call_indirect(self, nargs):
        self.ldr_sp(16, 16 * nargs)
        self.i(0xD63F0000 | (16 << 5))                      # blr x16
        self.sp_add(16 * (nargs + 1))
        self.depth -= nargs + 1

    def push_ret(self):
        self.push(0)

    def pop_ret(self):
        self.pop(0)

    def zero_ret(self):
        self.mov_imm(0, 0)

    def prologue(self, frame):
        self.i(0xA9BF7BFD)                                   # stp x29, x30, [sp, #-16]!
        self.i(0x910003FD)                                   # mov x29, sp
        self.sp_sub((frame + 15) & ~15)

    def epilogue(self):
        self.i(0x910003BF)                                   # mov sp, x29
        self.i(0xA8C17BFD)                                   # ldp x29, x30, [sp], #16
        self.i(0xD65F03C0)                                   # ret

    def memcpy(self, n):
        self.ldr_sp(1, 0)                                    # src (top)
        self.ldr_sp(0, 16)                                   # dst
        self.sp_add(32)
        self.depth -= 2
        if n:
            self.mov_imm(2, n)
            loop = len(self.code)
            self.i(0x38401400 | (1 << 5) | 3)                # ldrb w3, [x1], #1
            self.i(0x38001400 | (0 << 5) | 3)                # strb w3, [x0], #1
            self.i(0xF1000400 | (2 << 5) | 2)                # subs x2, x2, #1
            off = (loop - len(self.code)) // 4
            self.i(0x54000000 | ((off & 0x7FFFF) << 5) | COND["ne"])

    def memzero(self, n):
        self.ldr_sp(0, 0)
        self.sp_add(16)
        self.depth -= 1
        if n:
            self.mov_imm(2, n)
            loop = len(self.code)
            self.i(0x38001400 | (0 << 5) | 31)               # strb wzr, [x0], #1
            self.i(0xF1000400 | (2 << 5) | 2)
            off = (loop - len(self.code)) // 4
            self.i(0x54000000 | ((off & 0x7FFFF) << 5) | COND["ne"])

    def syscall(self, nr, nargs):
        for k in range(nargs):                               # first argument is the deepest cell
            self.ldr_sp(k, 16 * (nargs - 1 - k))
        self.mov_imm(8, nr)
        self.i(0xD4000001)                                   # svc #0
        self.sp_add(16 * nargs)
        self.depth -= nargs
        self.push(0)

    def hw(self, name):
        raise NotImplementedError(name)

    # ---- program entry / abort ------------------------------------------------------------------
    def entry(self, main_label, nargs):
        self.label("_start")
        if nargs:
            self.ldr_sp(0, 0)                                # argc
            self.i(0x910023E1)                               # add x1, sp, #8  (argv)
            self.push(0)
            self.push(1)
        self.branch_to(main_label, "b26", 0x94000000)
        self.depth = 0
        self.mov_imm(8, 94)                                  # exit_group(x0)
        self.i(0xD4000001)

    def panic_stub(self, msg_label, n, sys_write, sys_exit):
        for k in range(4):
            self.fixup(msg_label, "mov64", k)
            self.i((0xD2800000 if k == 0 else 0xF2800000) | (k << 21) | 1)   # x1 = &msg
        self.mov_imm(0, 2)
        self.mov_imm(2, n)
        self.mov_imm(8, sys_write)
        self.i(0xD4000001)
        self.mov_imm(0, 134)
        self.mov_imm(8, sys_exit)
        self.i(0xD4000001)

    # ---- link-time patching ------------------------------------------------------------------------
    def patch(self, code, off, kind, addend, target, pc):
        w = struct.unpack_from("<I", code, off)[0]
        if kind == "b26":
            d = (target - pc) // 4
            w |= d & 0x3FFFFFF
        elif kind == "cb19":
            d = (target - pc) // 4
            if not -(1 << 18) <= d < (1 << 18):
                raise ValueError("conditional branch out of range")
            w |= (d & 0x7FFFF) << 5
        elif kind == "mov64":
            w |= ((target >> (16 * addend)) & 0xFFFF) << 5
        else:
            raise ValueError(kind)
        struct.pack_into("<I", code, off, w)
