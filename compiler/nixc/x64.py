# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""x86-64 assembly representation: registers, operands, instruction IR and a
NASM/Intel-syntax text printer.

The code generator builds a list of items:
    ("label", name)
    ("ins", op, operand, ...)
Operands are `Reg`, `Mem`, `int` immediates, or `str` labels.
"""


class Reg:
    def __init__(self, num, n64, n32, n16, n8):
        self.num = num
        self.names = {8: n64, 4: n32, 2: n16, 1: n8}

    def __repr__(self):
        return self.names[8]


RAX = Reg(0, "rax", "eax", "ax", "al")
RCX = Reg(1, "rcx", "ecx", "cx", "cl")
RDX = Reg(2, "rdx", "edx", "dx", "dl")
RBX = Reg(3, "rbx", "ebx", "bx", "bl")
RSP = Reg(4, "rsp", "esp", "sp", "spl")
RBP = Reg(5, "rbp", "ebp", "bp", "bpl")
RSI = Reg(6, "rsi", "esi", "si", "sil")
RDI = Reg(7, "rdi", "edi", "di", "dil")
R8 = Reg(8, "r8", "r8d", "r8w", "r8b")
R9 = Reg(9, "r9", "r9d", "r9w", "r9b")
R10 = Reg(10, "r10", "r10d", "r10w", "r10b")
R11 = Reg(11, "r11", "r11d", "r11w", "r11b")
R12 = Reg(12, "r12", "r12d", "r12w", "r12b")
R13 = Reg(13, "r13", "r13d", "r13w", "r13b")
R14 = Reg(14, "r14", "r14d", "r14w", "r14b")
R15 = Reg(15, "r15", "r15d", "r15w", "r15b")
BY_NAME = {r.names[8]: r for r in (RAX, RCX, RDX, RBX, RSP, RBP, RSI, RDI, R8, R9, R10, R11,
                                    R12, R13, R14, R15)}


class Mem:
    """Memory operand [base + index*scale + disp] or [rip + label + disp];
    `size` is the access size in bytes."""

    def __init__(self, base=None, disp=0, size=8, label=None, index=None, scale=1):
        self.base, self.disp, self.size, self.label = base, disp, size, label
        self.index, self.scale = index, scale

    def copy(self, **kw):
        m = Mem(self.base, self.disp, self.size, self.label, self.index, self.scale)
        m.__dict__.update(kw)
        return m


SIZE_WORD = {1: "byte", 2: "word", 4: "dword", 8: "qword"}
ALU = ("add", "or", "and", "sub", "xor", "cmp")
JCC = {"je": 4, "jne": 5, "jl": 0xC, "jge": 0xD, "jle": 0xE, "jg": 0xF,
       "jb": 2, "jae": 3, "jbe": 6, "ja": 7}
SETCC = {"set" + k[1:]: v for k, v in JCC.items()}
INVERT = {"je": "jne", "jne": "je", "jl": "jge", "jge": "jl", "jle": "jg", "jg": "jle",
          "jb": "jae", "jae": "jb", "jbe": "ja", "ja": "jbe"}
SWAP = {"je": "je", "jne": "jne", "jl": "jg", "jg": "jl", "jle": "jge", "jge": "jle",
        "jb": "ja", "ja": "jb", "jbe": "jae", "jae": "jbe"}


def fmt_mem(m, with_size=True):
    if m.label:
        inner = f"rel {m.label}"
    else:
        inner = m.base.names[8] if m.base else ""
        if m.index:
            inner += f"+{m.index.names[8]}" + (f"*{m.scale}" if m.scale != 1 else "")
    if m.disp:
        inner += f"{m.disp:+d}"
    pre = SIZE_WORD[m.size] + " " if with_size else ""
    return f"{pre}[{inner}]"


def fmt(op, args):
    """Intel-syntax text of one instruction."""
    a = args
    if op == "mov":
        d, s = a
        if isinstance(d, Mem):
            return f"mov {fmt_mem(d)}, {s if isinstance(s, int) else s.names[d.size]}"
        if isinstance(s, Mem):
            return f"mov {d.names[8]}, {fmt_mem(s)}"
        if isinstance(s, int):
            return f"mov {d.names[4] if 0 <= s < 1 << 32 else d.names[8]}, {s}"
        return f"mov {d.names[8]}, {s.names[8]}"
    if op == "zero":
        return f"xor {a[0].names[4]}, {a[0].names[4]}"
    if op == "load":
        r, m, signed = a
        if m.size == 8:
            return f"mov {r.names[8]}, {fmt_mem(m)}"
        if m.size == 4:
            return (f"movsxd {r.names[8]}, {fmt_mem(m)}" if signed
                    else f"mov {r.names[4]}, {fmt_mem(m)}")
        return f"{'movsx' if signed else 'movzx'} {r.names[8]}, {fmt_mem(m)}"
    if op == "ext":
        kind, r = a
        if kind == "zx32":
            return f"mov {r.names[4]}, {r.names[4]}"
        src = r.names[{"8": 1, "16": 2}.get(kind[2:], 4)]
        return f"{'movsxd' if kind == 'sx32' else 'movsx' if kind[0] == 's' else 'movzx'} {r.names[8]}, {src}"
    if op == "lea":
        return f"lea {a[0].names[8]}, {fmt_mem(a[1], False)}"
    if op in ALU:
        d, s = a
        dst = fmt_mem(d) if isinstance(d, Mem) else d.names[8]
        src = s if isinstance(s, int) else fmt_mem(s) if isinstance(s, Mem) else s.names[8]
        return f"{op} {dst}, {src}"
    if op == "imul":
        s = a[1]
        return f"imul {a[0].names[8]}, {fmt_mem(s) if isinstance(s, Mem) else s.names[8]}"
    if op == "imul3":
        s = a[1]
        return f"imul {a[0].names[8]}, {fmt_mem(s) if isinstance(s, Mem) else s.names[8]}, {a[2]}"
    if op == "test":
        return f"test {a[0].names[8]}, {a[1].names[8]}"
    if op in ("idiv", "div", "neg", "not"):
        x = a[0]
        return f"{op} {fmt_mem(x) if isinstance(x, Mem) else x.names[8]}"
    if op in ("push", "pop"):
        return f"{op} {a[0].names[8]}"
    if op in ("shl", "shr", "sar"):
        return f"{op} {a[0].names[8]}, cl"
    if op in ("shli", "shri", "sari"):
        return f"{op[:3]} {a[0].names[8]}, {a[1]}"
    if op in ("cqo", "ret", "syscall", "ud2", "hlt", "cli"):
        return op
    if op == "out_dx_al":
        return "out dx, al"
    if op == "in_al_dx":
        return "in al, dx"
    if op == "rep_movsb":
        return "rep movsb"
    if op == "rep_stosb":
        return "rep stosb"
    if op == "call":
        x = a[0]
        if isinstance(x, Mem):
            return f"call {fmt_mem(x)}"
        return f"call {x.names[8] if isinstance(x, Reg) else x}"
    if op == "jmp" or op in JCC:
        return f"{op} {a[0]}"
    if op in SETCC:
        return f"{op} {a[0].names[1]}"
    raise ValueError(f"cannot print {op}")


def format_text(items, rodata, rodata_labels, data, data_labels, bss):
    """Render the whole program as NASM-compatible assembly text."""
    out = ["; Generated by nixc - NASM syntax, Linux x86-64", "bits 64", "default rel",
           "global _start", "", "section .text"]
    for it in items:
        if it[0] == "label":
            out.append(f"{it[1]}:")
        else:
            out.append("    " + fmt(it[1], it[2:]))
    if rodata_labels:
        out += ["", "section .rodata"]
        bounds = sorted(rodata_labels.items(), key=lambda kv: kv[1]) + [("", len(rodata))]
        for (name, start), (_, end) in zip(bounds, bounds[1:]):
            out.append(f"{name}: db {', '.join(str(b) for b in rodata[start:end])}")
    if data:
        out += ["", "section .data"]
        for name, value in data:
            if isinstance(value, str):
                out.append(f"{name}: dq {value}")
            else:
                out.append(f"{name}: db {', '.join(str(b) for b in value)}")
    if bss:
        out += ["", "section .bss"]
        for name, size in bss:
            out.append(f"{name}: resb {size}")
    return "\n".join(out) + "\n"
