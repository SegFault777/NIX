# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Base class of the stack-machine backends.

A machine turns the operations used by `StackGen` into machine code.  The
evaluation stack holds 64-bit cells; `depth` counts them so the generator can
check that every statement leaves the stack balanced.
"""
import struct


class Machine:
    name = "?"
    e_machine = 0
    elf_bits = 64
    default_base = 0x400000

    def __init__(self):
        self.code = bytearray()
        self.labels = {}
        self.fixups = []            # (offset, label, kind, addend)
        self.depth = 0

    # ---- emission helpers --------------------------------------------------
    def label(self, name):
        if name in self.labels:
            raise ValueError(f"duplicate label {name}")
        self.labels[name] = len(self.code)

    def adjust_depth(self, n):
        self.depth += n

    def fixup(self, label, kind, addend=0):
        self.fixups.append((len(self.code), label, kind, addend))

    def b(self, *bs):
        self.code += bytes(bs)

    def u32(self, v):
        self.code += struct.pack("<I", v & 0xFFFFFFFF)

    def finish(self):
        pass

    # ---- the operations (implemented by subclasses) ----------------------------
    # push_imm(v) push_local_addr(disp) push_label_addr(label) load(size, signed)
    # store(size) binop(op) divop(op, signed) cmp(cc) neg not_ lnot ext(size, signed)
    # dup drop swap pick(k) jmp jz jnz call_label(label, nargs) call_indirect(nargs)
    # push_ret pop_ret zero_ret prologue(frame) epilogue memcpy(n) memzero(n)
    # syscall(nr, nargs) hw(name) entry(main_label, nargs) panic_stub(...)
