# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""x86-64 machine-code encoder.

Turns the instruction IR of `x64.py` into bytes.  Every branch, call and
rip-relative operand uses a 32-bit pc-relative displacement that is patched
later by the linker (`elf.py`), so encoding is a single pass.  Immediates use
the short imm8 / zero-extending forms whenever they fit.
"""
from .x64 import ALU, JCC, SETCC, Mem, Reg, fmt

ALU_RR = {"add": 0x01, "or": 0x09, "and": 0x21, "sub": 0x29, "xor": 0x31, "cmp": 0x39}
ALU_RM = {"add": 0x03, "or": 0x0B, "and": 0x23, "sub": 0x2B, "xor": 0x33, "cmp": 0x3B}
ALU_EXT = {"add": 0, "or": 1, "and": 4, "sub": 5, "xor": 6, "cmp": 7}
SCALE_BITS = {1: 0, 2: 1, 4: 2, 8: 3}


def fits8(v):
    return -128 <= v < 128


def i32(v):
    if not -(1 << 31) <= v < (1 << 31):
        raise ValueError(f"immediate {v} does not fit in 32 bits")
    return (v & 0xFFFFFFFF).to_bytes(4, "little")


def i8(v):
    return (v & 0xFF).to_bytes(1, "little")


def enc_rm(opcode, reg, rm, w=1, prefix=b"", force_rex=False, imm_len=0):
    """Encode `opcode /r` with `reg` (int) and an `rm` operand (Reg or Mem).
    Returns (bytes, fixup); fixup is (offset, label, addend) for rip operands."""
    rex = 0x40 | (w << 3) | ((reg >> 3) << 2)
    fixup = None
    if isinstance(rm, Reg):
        rex |= rm.num >> 3
        tail = bytes([0xC0 | ((reg & 7) << 3) | (rm.num & 7)])
    elif rm.label:
        tail = bytes([((reg & 7) << 3) | 5]) + b"\0\0\0\0"
        fixup = (rm.label, rm.disp - imm_len)
    else:
        base, disp = rm.base.num, rm.disp
        rex |= base >> 3
        lo = base & 7
        if disp == 0 and lo != 5:
            mod, d = 0, b""
        elif fits8(disp):
            mod, d = 1, i8(disp)
        else:
            mod, d = 2, i32(disp)
        if rm.index is not None:
            rex |= (rm.index.num >> 3) << 1
            tail = bytes([(mod << 6) | ((reg & 7) << 3) | 4,
                          (SCALE_BITS[rm.scale] << 6) | ((rm.index.num & 7) << 3) | lo]) + d
        else:
            tail = bytes([(mod << 6) | ((reg & 7) << 3) | lo])
            if lo == 4:
                tail += b"\x24"
            tail += d
    head = prefix + (bytes([rex]) if rex != 0x40 or force_rex else b"")
    out = head + opcode + tail
    if fixup:
        return out, (len(out) - 4, fixup[0], fixup[1])
    return out, None


def encode(op, a):
    """Encode one instruction -> (bytes, fixup or None).
    A fixup is (offset_in_bytes, label, addend); the 32-bit field is pc-relative."""
    if op == "mov":
        d, s = a
        if isinstance(d, Mem):
            sz = d.size
            if isinstance(s, int):
                if sz == 1:
                    b, f = enc_rm(b"\xC6", 0, d, w=0, imm_len=1)
                    return b + i8(s), f
                if sz == 2:
                    b, f = enc_rm(b"\xC7", 0, d, w=0, prefix=b"\x66", imm_len=2)
                    return b + (s & 0xFFFF).to_bytes(2, "little"), f
                b, f = enc_rm(b"\xC7", 0, d, w=1 if sz == 8 else 0, imm_len=4)
                return b + (i32(s) if sz == 8 else (s & 0xFFFFFFFF).to_bytes(4, "little")), f
            if sz == 8:
                return enc_rm(b"\x89", s.num, d)
            if sz == 4:
                return enc_rm(b"\x89", s.num, d, w=0)
            if sz == 2:
                return enc_rm(b"\x89", s.num, d, w=0, prefix=b"\x66")
            return enc_rm(b"\x88", s.num, d, w=0, force_rex=True)
        if isinstance(s, Mem):
            return enc_rm(b"\x8B", d.num, s)
        if isinstance(s, int):
            if 0 <= s < (1 << 32):
                return (b"\x41" if d.num >= 8 else b"") + bytes([0xB8 + (d.num & 7)]) + i32(s - (1 << 32) if s >= 1 << 31 else s), None
            if -(1 << 31) <= s < 0:
                b, f = enc_rm(b"\xC7", 0, d, imm_len=4)
                return b + i32(s), f
            rex = 0x48 | (d.num >> 3)
            return bytes([rex, 0xB8 + (d.num & 7)]) + (s & (2**64 - 1)).to_bytes(8, "little"), None
        return enc_rm(b"\x89", s.num, d)
    if op == "zero":
        return enc_rm(b"\x31", a[0].num, a[0], w=0)
    if op == "load":
        r, m, signed = a
        sz = m.size
        if sz == 8:
            return enc_rm(b"\x8B", r.num, m)
        if sz == 4:
            return enc_rm(b"\x63", r.num, m) if signed else enc_rm(b"\x8B", r.num, m, w=0)
        if sz == 2:
            return enc_rm(b"\x0F\xBF" if signed else b"\x0F\xB7", r.num, m)
        return enc_rm(b"\x0F\xBE" if signed else b"\x0F\xB6", r.num, m)
    if op == "ext":
        kind, r = a
        if kind == "zx32":
            return enc_rm(b"\x89", r.num, r, w=0)
        opc = {"sx8": b"\x0F\xBE", "zx8": b"\x0F\xB6", "sx16": b"\x0F\xBF",
               "zx16": b"\x0F\xB7", "sx32": b"\x63"}[kind]
        return enc_rm(opc, r.num, r)
    if op == "lea":
        return enc_rm(b"\x8D", a[0].num, a[1])
    if op in ALU:
        d, s = a
        if isinstance(s, int):
            if fits8(s):
                b, f = enc_rm(b"\x83", ALU_EXT[op], d, imm_len=1)
                return b + i8(s), f
            b, f = enc_rm(b"\x81", ALU_EXT[op], d, imm_len=4)
            return b + i32(s), f
        if isinstance(s, Mem):
            return enc_rm(bytes([ALU_RM[op]]), d.num, s)
        return enc_rm(bytes([ALU_RR[op]]), s.num, d)
    if op == "imul":
        return enc_rm(b"\x0F\xAF", a[0].num, a[1])
    if op == "imul3":
        d, s, imm = a
        if fits8(imm):
            b, f = enc_rm(b"\x6B", d.num, s, imm_len=1)
            return b + i8(imm), f
        b, f = enc_rm(b"\x69", d.num, s, imm_len=4)
        return b + i32(imm), f
    if op == "test":
        return enc_rm(b"\x85", a[1].num, a[0])
    if op in ("idiv", "div", "neg", "not"):
        return enc_rm(b"\xF7", {"idiv": 7, "div": 6, "neg": 3, "not": 2}[op], a[0])
    if op in ("shl", "shr", "sar"):
        return enc_rm(b"\xD3", {"shl": 4, "shr": 5, "sar": 7}[op], a[0])
    if op in ("shli", "shri", "sari"):
        b, f = enc_rm(b"\xC1", {"shli": 4, "shri": 5, "sari": 7}[op], a[0])
        return b + i8(a[1]), f
    if op in ("push", "pop"):
        r = a[0].num
        base = 0x50 if op == "push" else 0x58
        return (b"\x41" if r >= 8 else b"") + bytes([base + (r & 7)]), None
    if op == "cqo":
        return b"\x48\x99", None
    if op == "ret":
        return b"\xC3", None
    if op == "syscall":
        return b"\x0F\x05", None
    if op == "ud2":
        return b"\x0F\x0B", None
    if op == "hlt":
        return b"\xF4", None
    if op == "cli":
        return b"\xFA", None
    if op == "out_dx_al":
        return b"\xEE", None
    if op == "in_al_dx":
        return b"\xEC", None
    if op == "rep_movsb":
        return b"\xF3\xA4", None
    if op == "rep_stosb":
        return b"\xF3\xAA", None
    if op == "call":
        if isinstance(a[0], (Reg, Mem)):
            return enc_rm(b"\xFF", 2, a[0], w=0)
        return b"\xE8\0\0\0\0", (1, a[0], 0)
    if op == "jmp":
        return b"\xE9\0\0\0\0", (1, a[0], 0)
    if op in JCC:
        return bytes([0x0F, 0x80 + JCC[op]]) + b"\0\0\0\0", (2, a[0], 0)
    if op in SETCC:
        r = a[0]
        rex = (b"\x41" if r.num >= 8 else b"\x40") if r.num >= 4 else b""
        return rex + bytes([0x0F, 0x90 + SETCC[op], 0xC0 | (r.num & 7)]), None
    raise ValueError(f"cannot encode {op}")


class Assembled:
    def __init__(self):
        self.code = bytearray()
        self.labels = {}      # name -> offset in the code section
        self.fixups = []      # (offset of rel32 field, label, addend)
        self.listing = []     # (offset, bytes, text) per instruction / label


def assemble(items):
    out = Assembled()
    for it in items:
        if it[0] == "label":
            if it[1] in out.labels:
                raise ValueError(f"duplicate label {it[1]}")
            out.labels[it[1]] = len(out.code)
            out.listing.append((len(out.code), b"", it[1] + ":"))
            continue
        op, args = it[1], it[2:]
        data, fix = encode(op, args)
        start = len(out.code)
        out.code += data
        if fix:
            out.fixups.append((start + fix[0], fix[1], fix[2]))
        out.listing.append((start, data, fmt(op, args)))
    return out
