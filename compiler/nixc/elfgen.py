# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Static ELF writer (32- and 64-bit) for the stack-machine backends."""
import struct

PAGE = 0x1000


def _up(n, a):
    return (n + a - 1) // a * a


def link(machine, rodata, rodata_labels, data, data_relocs, data_labels, bss_labels, bss_size,
         ptr_size, base=None, entry="_start"):
    """Returns (image bytes, label -> address)."""
    is64 = machine.elf_bits == 64
    base = base or machine.default_base
    ehsize, phsize = (64, 56) if is64 else (52, 32)
    have_rw = bool(data) or bss_size > 0
    nph = 2 if have_rw else 1
    text_off = _up(ehsize + nph * phsize, 16)
    code = bytearray(machine.code)
    ro_off = _up(text_off + len(code), 16)
    rx_end = ro_off + len(rodata)
    rw_off = _up(rx_end, PAGE)
    rw_addr = base + rw_off
    data_len = _up(len(data), 16)
    addr = {n: base + text_off + o for n, o in machine.labels.items()}
    addr.update({n: base + ro_off + o for n, o in rodata_labels.items()})
    addr.update({n: rw_addr + o for n, o in data_labels.items()})
    addr.update({n: rw_addr + data_len + o for n, o in bss_labels.items()})
    for off, label, kind, addend in machine.fixups:
        if label not in addr:
            raise ValueError(f"undefined label {label}")
        machine.patch(code, off, kind, addend, addr[label], base + text_off + off)
    dbytes = bytearray(data)
    fmt = "<Q" if is64 else "<I"
    for off, label in data_relocs:
        dbytes[off:off + ptr_size] = struct.pack(fmt, addr[label])
    if is64:
        ehdr = (b"\x7fELF" + bytes([2, 1, 1, 0]) + b"\0" * 8 +
                struct.pack("<HHIQQQIHHHHHH", 2, machine.e_machine, 1, addr[entry], ehsize, 0, 0,
                            ehsize, phsize, nph, 0, 0, 0))
        ph = struct.pack("<IIQQQQQQ", 1, 5, 0, base, base, rx_end, rx_end, PAGE)
        if have_rw:
            ph += struct.pack("<IIQQQQQQ", 1, 6, rw_off, rw_addr, rw_addr, len(dbytes),
                              data_len + bss_size, PAGE)
    else:
        ehdr = (b"\x7fELF" + bytes([1, 1, 1, 0]) + b"\0" * 8 +
                struct.pack("<HHIIIIIHHHHHH", 2, machine.e_machine, 1, addr[entry], ehsize, 0, 0,
                            ehsize, phsize, nph, 0, 0, 0))
        ph = struct.pack("<IIIIIIII", 1, 0, base, base, rx_end, rx_end, 5, PAGE)
        if have_rw:
            ph += struct.pack("<IIIIIIII", 1, rw_off, rw_addr, rw_addr, len(dbytes),
                              data_len + bss_size, 6, PAGE)
    img = bytearray(ehdr + ph)
    img += b"\0" * (text_off - len(img))
    img += code
    img += b"\0" * (ro_off - len(img))
    img += rodata
    if have_rw:
        img += b"\0" * (rw_off - len(img))
        img += dbytes
    return bytes(img), addr
