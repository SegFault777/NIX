# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""32-bit x86 machine (i386, i486, i586, i686).

A cell is 64 bits wide: two stack words, low word at the lower address.  The
code uses only instructions of the 80386 (no cmov, bswap, cmpxchg, cpuid, ...),
so it runs on every processor of the family; the `cpu` level of the target
only decides which extra instructions a future optimiser may use.
All registers are scratch registers between operations; ebp is the frame pointer.
System calls use `int 0x80` with the Linux i386 numbers.
"""
import struct

from .machine import Machine

EAX, ECX, EDX, EBX, ESP, EBP, ESI, EDI = range(8)
SETCC = {"lt": 0x9C, "ge": 0x9D, "ltu": 0x92, "geu": 0x93, "gt": 0x9C, "le": 0x9D, "gtu": 0x92, "leu": 0x93,
         "eq": 0x94, "ne": 0x95}
ALUM = {"add": (0x01, 0x11), "sub": (0x29, 0x19), "and": (0x21, 0x21), "or": (0x09, 0x09), "xor": (0x31, 0x31)}


class X86(Machine):
    name = "x86"
    e_machine = 3
    elf_bits = 32
    default_base = 0x08048000

    def __init__(self, cpu="i386"):
        super().__init__()
        self.cpu = cpu
        self.nl = 0
        self.need_divmod = False

    # ---- encoders -------------------------------------------------------------
    def rm(self, reg, base, disp):
        """ModRM (+SIB, displacement) for [base + disp]."""
        if disp == 0 and base != EBP:
            mod = 0
        elif -128 <= disp < 128:
            mod = 1
        else:
            mod = 2
        self.b((mod << 6) | (reg << 3) | base)
        if base == ESP:
            self.b(0x24)
        if mod == 1:
            self.b(disp & 0xFF)
        elif mod == 2:
            self.u32(disp)

    def op_rm(self, opcode, reg, base, disp):
        self.code += bytes(opcode) if isinstance(opcode, (bytes, list, tuple)) else bytes([opcode])
        self.rm(reg, base, disp)

    def mov_r_m(self, r, base, disp):
        self.op_rm(0x8B, r, base, disp)

    def mov_m_r(self, base, disp, r):
        self.op_rm(0x89, r, base, disp)

    def mov_r_imm(self, r, v):
        self.b(0xB8 + r)
        self.u32(v)

    def push_r(self, r):
        self.b(0x50 + r)

    def pop_r(self, r):
        self.b(0x58 + r)

    def push_imm32(self, v):
        v &= 0xFFFFFFFF
        sv = v - (1 << 32) if v >> 31 else v
        if -128 <= sv < 128:
            self.b(0x6A, v & 0xFF)
        else:
            self.b(0x68)
            self.u32(v)

    def add_esp(self, n):
        if n:
            if n < 128:
                self.b(0x83, 0xC4, n)
            else:
                self.b(0x81, 0xC4)
                self.u32(n)

    def sub_esp(self, n):
        if n:
            if n < 128:
                self.b(0x83, 0xEC, n)
            else:
                self.b(0x81, 0xEC)
                self.u32(n)

    def jcc(self, cc, label):                    # cc: 0F 8x opcode byte
        self.b(0x0F, cc)
        self.fixup(label, "rel32")
        self.u32(0)

    def new_label(self):
        self.nl += 1
        return f".x{self.nl}"

    def store_top(self):                         # mov [esp], eax ; mov [esp+4], edx
        self.mov_m_r(ESP, 0, EAX)
        self.mov_m_r(ESP, 4, EDX)

    def load_top(self):
        self.mov_r_m(EAX, ESP, 0)
        self.mov_r_m(EDX, ESP, 4)

    # ---- stack operations ---------------------------------------------------------------
    def push_imm(self, v):
        v &= (1 << 64) - 1
        self.push_imm32(v >> 32)
        self.push_imm32(v & 0xFFFFFFFF)
        self.depth += 1

    def push_local_addr(self, disp):
        self.op_rm(0x8D, EAX, EBP, disp)         # lea eax, [ebp+disp]
        self.b(0x6A, 0)
        self.push_r(EAX)
        self.depth += 1

    def push_label_addr(self, label):
        self.b(0x6A, 0)
        self.b(0x68)
        self.fixup(label, "abs32")
        self.u32(0)
        self.depth += 1

    def load(self, size, signed):
        self.mov_r_m(EAX, ESP, 0)
        if size == 8:
            self.mov_r_m(EDX, EAX, 4)
            self.mov_r_m(EAX, EAX, 0)
        else:
            if size == 4:
                self.mov_r_m(EAX, EAX, 0)
            elif size == 2:
                self.op_rm([0x0F, 0xBF if signed else 0xB7], EAX, EAX, 0)
            else:
                self.op_rm([0x0F, 0xBE if signed else 0xB6], EAX, EAX, 0)
            if signed:
                self.b(0x99)                     # cdq
            else:
                self.b(0x31, 0xD2)               # xor edx, edx
        self.store_top()

    def store(self, size):
        self.mov_r_m(EAX, ESP, 0)
        self.mov_r_m(EDX, ESP, 4)
        self.mov_r_m(ECX, ESP, 8)
        if size == 8:
            self.mov_m_r(ECX, 0, EAX)
            self.mov_m_r(ECX, 4, EDX)
        elif size == 4:
            self.mov_m_r(ECX, 0, EAX)
        elif size == 2:
            self.b(0x66)
            self.mov_m_r(ECX, 0, EAX)
        else:
            self.op_rm(0x88, EAX, ECX, 0)
        self.add_esp(16)
        self.depth -= 2

    def binop(self, op):
        if op in ALUM:
            lo, hi = ALUM[op]
            self.mov_r_m(EAX, ESP, 0)
            self.mov_r_m(EDX, ESP, 4)
            self.add_esp(8)
            self.op_rm(lo, EAX, ESP, 0)
            self.op_rm(hi, EDX, ESP, 4)
        elif op == "mul":
            self.mov_r_m(EAX, ESP, 8)
            self.op_rm(0xF7, 4, ESP, 0)          # mul dword [esp]   edx:eax = a_lo * b_lo
            self.b(0x89, 0xC1)                   # mov ecx, eax
            self.b(0x89, 0xD6)                   # mov esi, edx
            self.mov_r_m(EAX, ESP, 8)
            self.op_rm([0x0F, 0xAF], EAX, ESP, 4)   # imul eax, [esp+4]     a_lo * b_hi
            self.b(0x01, 0xC6)                   # add esi, eax
            self.mov_r_m(EAX, ESP, 12)
            self.op_rm([0x0F, 0xAF], EAX, ESP, 0)   # imul eax, [esp]       a_hi * b_lo
            self.b(0x01, 0xC6)
            self.add_esp(8)
            self.mov_m_r(ESP, 0, ECX)
            self.mov_m_r(ESP, 4, ESI)
        else:                                    # shl shr sar
            self.mov_r_m(ECX, ESP, 0)
            self.add_esp(8)
            self.b(0x83, 0xE1, 63)               # and ecx, 63
            self.load_top()
            big, done = self.new_label(), self.new_label()
            self.b(0x83, 0xF9, 32)               # cmp ecx, 32
            self.jcc(0x83, big)                  # jae big
            if op == "shl":
                self.b(0x0F, 0xA5, 0xC2)         # shld edx, eax, cl
                self.b(0xD3, 0xE0)               # shl eax, cl
            elif op == "shr":
                self.b(0x0F, 0xAD, 0xD0)         # shrd eax, edx, cl
                self.b(0xD3, 0xEA)               # shr edx, cl
            else:
                self.b(0x0F, 0xAD, 0xD0)
                self.b(0xD3, 0xFA)               # sar edx, cl
            self.b(0xE9)
            self.fixup(done, "rel32")
            self.u32(0)
            self.label(big)
            if op == "shl":
                self.b(0x89, 0xC2)               # mov edx, eax
                self.b(0xD3, 0xE2)               # shl edx, cl
                self.b(0x31, 0xC0)               # xor eax, eax
            elif op == "shr":
                self.b(0x89, 0xD0)               # mov eax, edx
                self.b(0xD3, 0xE8)               # shr eax, cl
                self.b(0x31, 0xD2)               # xor edx, edx
            else:
                self.b(0x89, 0xD0)
                self.b(0xD3, 0xF8)               # sar eax, cl
                self.b(0xC1, 0xFA, 31)           # sar edx, 31
            self.label(done)
            self.store_top()
        self.depth -= 1

    def neg64(self, disp):                       # negate the cell at [esp+disp]
        self.op_rm(0xF7, 3, ESP, disp)           # neg dword [..]
        self.op_rm(0x83, 2, ESP, disp + 4)       # adc dword [..+4], 0
        self.b(0)
        self.op_rm(0xF7, 3, ESP, disp + 4)       # neg dword [..+4]

    def divop(self, op, signed):
        self.need_divmod = True
        if signed:
            self.b(0x31, 0xDB)                   # xor ebx, ebx
            for disp, bit in ((8, 1), (0, 2)):
                pos = self.new_label()
                self.mov_r_m(EAX, ESP, disp + 4)
                self.b(0x85, 0xC0)               # test eax, eax
                self.jcc(0x89, pos)              # jns
                self.neg64(disp)
                self.b(0x83, 0xCB, bit)          # or ebx, bit
                self.label(pos)
        self.b(0xE8)
        self.fixup("__nix_udivmod64", "rel32")
        self.u32(0)
        if op == "/":                            # quotient in edi:esi
            self.b(0x89, 0xF0)                   # mov eax, esi
            self.b(0x89, 0xFA)                   # mov edx, edi
        # remainder is already in edx:eax
        self.add_esp(16)
        self.push_r(EDX)
        self.push_r(EAX)
        if signed:
            skip = self.new_label()
            if op == "/":                        # negative when exactly one operand was negative
                self.b(0x89, 0xD8)               # mov eax, ebx
                self.b(0x83, 0xF0, 3)            # xor eax, 3  -> 1,2 become 2,1 ; 0,3 become 3,0
                self.b(0x83, 0xF8, 3)            # cmp eax, 3
                self.jcc(0x84, skip)             # je skip   (signs equal)
                self.b(0x83, 0xF8, 0)
                self.jcc(0x84, skip)             # je skip   (signs equal)
            else:                                # remainder takes the sign of the dividend
                self.b(0xF6, 0xC3, 1)            # test bl, 1
                self.jcc(0x84, skip)             # je skip
            self.neg64(0)
            self.label(skip)
        self.depth -= 1

    def cmp(self, cc):
        if cc in ("eq", "ne"):
            self.mov_r_m(EAX, ESP, 8)
            self.op_rm(0x33, EAX, ESP, 0)        # xor eax, [esp]
            self.mov_r_m(EDX, ESP, 12)
            self.op_rm(0x33, EDX, ESP, 4)
            self.b(0x09, 0xD0)                   # or eax, edx
        elif cc in ("lt", "ge", "ltu", "geu"):
            self.mov_r_m(EAX, ESP, 8)
            self.mov_r_m(EDX, ESP, 12)
            self.op_rm(0x2B, EAX, ESP, 0)        # sub eax, [esp]
            self.op_rm(0x1B, EDX, ESP, 4)        # sbb edx, [esp+4]
        else:
            self.mov_r_m(EAX, ESP, 0)
            self.mov_r_m(EDX, ESP, 4)
            self.op_rm(0x2B, EAX, ESP, 8)
            self.op_rm(0x1B, EDX, ESP, 12)
        self.b(0x0F, SETCC[cc], 0xC0)            # setcc al
        self.b(0x0F, 0xB6, 0xC0)                 # movzx eax, al
        self.add_esp(16)
        self.b(0x6A, 0)
        self.push_r(EAX)
        self.depth -= 1

    def neg(self):
        self.op_rm(0xF7, 3, ESP, 0)
        self.op_rm(0x83, 2, ESP, 4)
        self.b(0)
        self.op_rm(0xF7, 3, ESP, 4)

    def not_(self):
        self.op_rm(0xF7, 2, ESP, 0)
        self.op_rm(0xF7, 2, ESP, 4)

    def lnot(self):
        self.mov_r_m(EAX, ESP, 0)
        self.op_rm(0x0B, EAX, ESP, 4)            # or eax, [esp+4]
        self.b(0x0F, 0x94, 0xC0)                 # sete al
        self.b(0x0F, 0xB6, 0xC0)
        self.mov_m_r(ESP, 0, EAX)
        self.op_rm(0xC7, 0, ESP, 4)
        self.u32(0)

    def ext(self, size, signed):
        if size == 4:
            if signed:
                self.mov_r_m(EAX, ESP, 0)
                self.b(0x99)
                self.mov_m_r(ESP, 4, EDX)
            else:
                self.op_rm(0xC7, 0, ESP, 4)
                self.u32(0)
            return
        self.op_rm([0x0F, (0xBF if signed else 0xB7) if size == 2 else (0xBE if signed else 0xB6)], EAX, ESP, 0)
        if signed:
            self.b(0x99)
        else:
            self.b(0x31, 0xD2)
        self.store_top()

    def dup(self):
        self.pick(0)

    def pick(self, k):
        self.op_rm(0xFF, 6, ESP, 8 * k + 4)      # push dword [esp+8k+4]  (high word)
        self.op_rm(0xFF, 6, ESP, 8 * k + 4)      # push dword [esp+8k+4]  (low word, shifted by the push)
        self.depth += 1

    def drop(self):
        self.add_esp(8)
        self.depth -= 1

    def swap(self):
        self.mov_r_m(EAX, ESP, 0)
        self.mov_r_m(EDX, ESP, 4)
        self.mov_r_m(ECX, ESP, 8)
        self.mov_r_m(ESI, ESP, 12)
        self.mov_m_r(ESP, 0, ECX)
        self.mov_m_r(ESP, 4, ESI)
        self.mov_m_r(ESP, 8, EAX)
        self.mov_m_r(ESP, 12, EDX)

    # ---- control flow ------------------------------------------------------------------
    def jmp(self, label):
        self.b(0xE9)
        self.fixup(label, "rel32")
        self.u32(0)

    def _branch(self, label, cc):
        self.mov_r_m(EAX, ESP, 0)
        self.mov_r_m(EDX, ESP, 4)
        self.add_esp(8)
        self.depth -= 1
        self.b(0x09, 0xD0)                       # or eax, edx
        self.jcc(cc, label)

    def jz(self, label):
        self._branch(label, 0x84)

    def jnz(self, label):
        self._branch(label, 0x85)

    def call_label(self, label, nargs):
        self.b(0xE8)
        self.fixup(label, "rel32")
        self.u32(0)
        self.add_esp(8 * nargs)
        self.depth -= nargs

    def call_indirect(self, nargs):
        self.mov_r_m(EAX, ESP, 8 * nargs)
        self.b(0xFF, 0xD0)                       # call eax
        self.add_esp(8 * (nargs + 1))
        self.depth -= nargs + 1

    def push_ret(self):
        self.push_r(EDX)
        self.push_r(EAX)
        self.depth += 1

    def pop_ret(self):
        self.pop_r(EAX)
        self.pop_r(EDX)
        self.depth -= 1

    def zero_ret(self):
        self.b(0x31, 0xC0)
        self.b(0x31, 0xD2)

    def prologue(self, frame):
        self.push_r(EBP)
        self.b(0x89, 0xE5)                       # mov ebp, esp
        self.sub_esp((frame + 7) & ~7)

    def epilogue(self):
        self.b(0x89, 0xEC)                       # mov esp, ebp
        self.pop_r(EBP)
        self.b(0xC3)

    def memcpy(self, n):
        self.mov_r_m(ESI, ESP, 0)
        self.mov_r_m(EDI, ESP, 8)
        self.add_esp(16)
        self.depth -= 2
        if n:
            self.mov_r_imm(ECX, n)
            self.b(0xF3, 0xA4)                   # rep movsb

    def memzero(self, n):
        self.mov_r_m(EDI, ESP, 0)
        self.add_esp(8)
        self.depth -= 1
        if n:
            self.b(0x31, 0xC0)
            self.mov_r_imm(ECX, n)
            self.b(0xF3, 0xAA)                   # rep stosb

    def syscall(self, nr, nargs):
        save_ebp = nargs >= 6
        if save_ebp:
            self.push_r(EBP)
        extra = 4 if save_ebp else 0
        for k, reg in enumerate((EBX, ECX, EDX, ESI, EDI, EBP)[:nargs]):
            self.mov_r_m(reg, ESP, extra + 8 * (nargs - 1 - k))
        self.mov_r_imm(EAX, nr)
        self.b(0xCD, 0x80)
        if save_ebp:
            self.pop_r(EBP)
        self.add_esp(8 * nargs)
        neg, done = self.new_label(), self.new_label()
        self.b(0x3D)
        self.u32(0xFFFFF000)                     # cmp eax, -4096
        self.jcc(0x83, neg)                      # jae: an error number, sign extend
        self.b(0x31, 0xD2)
        self.b(0xE9)
        self.fixup(done, "rel32")
        self.u32(0)
        self.label(neg)
        self.b(0x83, 0xCA, 0xFF)                 # or edx, -1
        self.label(done)
        self.push_r(EDX)
        self.push_r(EAX)
        self.depth += 1 - nargs

    def hw(self, name):
        if name == "outb":
            self.mov_r_m(EAX, ESP, 0)
            self.mov_r_m(EDX, ESP, 8)
            self.add_esp(16)
            self.b(0xEE)
            self.depth -= 2
        elif name == "inb":
            self.mov_r_m(EDX, ESP, 0)
            self.b(0xEC)
            self.b(0x0F, 0xB6, 0xC0)
            self.mov_m_r(ESP, 0, EAX)
            self.op_rm(0xC7, 0, ESP, 4)
            self.u32(0)
        else:                                    # halt
            self.b(0xFA, 0xF4)

    # ---- entry, abort, helpers --------------------------------------------------------------
    def entry(self, main_label, nargs):
        self.label("_start")
        if nargs:
            self.mov_r_m(EAX, ESP, 0)            # argc
            self.op_rm(0x8D, ECX, ESP, 4)        # argv
            self.b(0x6A, 0)
            self.push_r(EAX)
            self.b(0x6A, 0)
            self.push_r(ECX)
        self.b(0xE8)
        self.fixup(main_label, "rel32")
        self.u32(0)
        self.depth = 0
        self.b(0x89, 0xC3)                       # mov ebx, eax
        self.mov_r_imm(EAX, 252)                 # exit_group
        self.b(0xCD, 0x80)

    def panic_stub(self, msg_label, n, sys_write, sys_exit):
        self.b(0xB9)
        self.fixup(msg_label, "abs32")
        self.u32(0)
        self.mov_r_imm(EDX, n)
        self.mov_r_imm(EBX, 2)
        self.mov_r_imm(EAX, sys_write)
        self.b(0xCD, 0x80)
        self.mov_r_imm(EBX, 134)
        self.mov_r_imm(EAX, sys_exit)
        self.b(0xCD, 0x80)

    def finish(self):
        if not self.need_divmod:
            return
        # unsigned 64-bit division: dividend [esp+12], divisor [esp+4] -> quotient edi:esi, remainder edx:eax
        self.label("__nix_udivmod64")
        self.mov_r_m(ESI, ESP, 12)
        self.mov_r_m(EDI, ESP, 16)
        self.b(0x31, 0xC0)
        self.b(0x31, 0xD2)
        self.mov_r_imm(ECX, 64)
        top, sub, skip = self.new_label(), self.new_label(), self.new_label()
        self.label(top)
        self.b(0xD1, 0xE6)                       # shl esi, 1
        self.b(0xD1, 0xD7)                       # rcl edi, 1
        self.b(0xD1, 0xD0)                       # rcl eax, 1
        self.b(0xD1, 0xD2)                       # rcl edx, 1
        self.jcc(0x82, sub)                      # carry out: remainder >= 2^64 > divisor
        self.op_rm(0x3B, EDX, ESP, 8)            # cmp edx, [esp+8]
        self.jcc(0x87, sub)                      # ja
        self.jcc(0x82, skip)                     # jb
        self.op_rm(0x3B, EAX, ESP, 4)            # cmp eax, [esp+4]
        self.jcc(0x82, skip)
        self.label(sub)
        self.op_rm(0x2B, EAX, ESP, 4)            # sub eax, [esp+4]
        self.op_rm(0x1B, EDX, ESP, 8)            # sbb edx, [esp+8]
        self.b(0x83, 0xCE, 1)                    # or esi, 1
        self.label(skip)
        self.b(0x49)                             # dec ecx
        self.jcc(0x85, top)                      # jnz
        self.b(0xC3)

    # ---- link-time patching -----------------------------------------------------------------------
    def patch(self, code, off, kind, addend, target, pc):
        if kind == "rel32":
            struct.pack_into("<i", code, off, target - (pc + 4))
        elif kind == "abs32":
            struct.pack_into("<I", code, off, target & 0xFFFFFFFF)
        else:
            raise ValueError(kind)
