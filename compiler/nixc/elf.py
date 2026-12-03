# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Static ELF64 writer for Linux x86-64 (no libc, no dynamic linking).

Layout (one RX segment, one RW segment for .bss):

    0x400000  ELF header + program headers + .text + .rodata
    bss_addr  .bss (zero-filled by the kernel)
"""
import struct

BASE = 0x400000
HDRS = 64 + 2 * 56
PAGE = 0x1000


def link(asm, rodata, rodata_labels, bss_labels, bss_size, entry="_start"):
    """Resolve labels, patch rel32 fields and return the ELF image bytes."""
    text_addr = BASE + HDRS
    ro_off = (len(asm.code) + 15) & ~15
    ro_addr = text_addr + ro_off
    file_size = HDRS + ro_off + len(rodata)
    bss_addr = ((BASE + file_size + PAGE - 1) & ~(PAGE - 1)) + PAGE

    addr = {n: text_addr + o for n, o in asm.labels.items()}
    addr.update({n: ro_addr + o for n, o in rodata_labels.items()})
    addr.update({n: bss_addr + o for n, o in bss_labels.items()})

    code = bytearray(asm.code)
    for off, label in asm.fixups:
        if label not in addr:
            raise ValueError(f"undefined label {label}")
        rel = addr[label] - (text_addr + off + 4)
        code[off:off + 4] = struct.pack("<i", rel)

    asm.linked = bytes(code)     # code with all rel32 fields patched
    body = bytes(code) + b"\0" * (ro_off - len(code)) + bytes(rodata)
    ehdr = b"\x7fELF" + bytes([2, 1, 1, 0]) + b"\0" * 8
    ehdr += struct.pack("<HHIQQQIHHHHHH", 2, 0x3E, 1, addr[entry], 64, 0, 0,
                        64, 56, 2, 0, 0, 0)
    ph1 = struct.pack("<IIQQQQQQ", 1, 5, 0, BASE, BASE, file_size, file_size, PAGE)
    ph2 = struct.pack("<IIQQQQQQ", 1, 6, 0, bss_addr, bss_addr, 0, max(bss_size, 1), PAGE)
    return ehdr + ph1 + ph2 + body, addr
