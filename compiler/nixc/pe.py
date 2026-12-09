# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""PE32+ (Windows x86-64) writer: a console program importing from kernel32.

Layout:  headers | .text (RX) | .rdata (R: constants + import tables) | .data (RW: data + bss)
The image is not relocatable (no dynamic base), so absolute addresses stored in
the data section are final.
"""
import struct

IMAGE_BASE = 0x140000000
SECT_ALIGN = 0x1000
FILE_ALIGN = 0x200
HEADERS = 0x200


def _up(n, a):
    return (n + a - 1) // a * a


def link(asm, rodata, rodata_labels, data, data_relocs, data_labels, bss_labels, bss_size,
         imports, entry="_start", stack_reserve=0x100000):
    """`imports` maps a DLL name to a list of function names; each gets the
    label `__imp_<name>` that addresses its import-table slot."""
    code_len = len(asm.code)
    text_rva = 0x1000
    rdata_rva = text_rva + _up(code_len, SECT_ALIGN)
    ro_len = len(rodata)
    # ---- import tables inside .rdata ------------------------------------
    imp_off = _up(ro_len, 8)
    ndll = len(imports)
    idt_off = imp_off
    idt_size = 20 * (ndll + 1)
    cur = idt_off + idt_size
    thunks = {}                      # dll -> (ilt_off, iat_off)
    for dll, fns in imports.items():
        ilt = cur
        cur += 8 * (len(fns) + 1)
        iat = cur
        cur += 8 * (len(fns) + 1)
        thunks[dll] = (ilt, iat)
    names_off = cur
    hint_names, name_off = {}, {}
    blob = bytearray()
    for dll, fns in imports.items():
        for f in fns:
            name_off[(dll, f)] = names_off + len(blob)
            blob += struct.pack("<H", 0) + f.encode() + b"\0"
            if len(blob) % 2:
                blob += b"\0"
    dll_off = {}
    for dll in imports:
        dll_off[dll] = names_off + len(blob)
        blob += dll.encode() + b"\0"
    rdata = bytearray(rodata) + b"\0" * (imp_off - ro_len)
    rdata += b"\0" * (cur - len(rdata)) + blob
    for dll, fns in imports.items():
        ilt, iat = thunks[dll]
        for i, f in enumerate(fns):
            ent = struct.pack("<Q", rdata_rva + name_off[(dll, f)])
            rdata[ilt + 8 * i:ilt + 8 * i + 8] = ent
            rdata[iat + 8 * i:iat + 8 * i + 8] = ent
    for i, dll in enumerate(imports):
        ilt, iat = thunks[dll]
        rdata[idt_off + 20 * i:idt_off + 20 * i + 20] = struct.pack(
            "<IIIII", rdata_rva + ilt, 0, 0, rdata_rva + dll_off[dll], rdata_rva + iat)
    first_iat = min(t[1] for t in thunks.values())
    iat_total = sum(8 * (len(f) + 1) for f in imports.values())
    data_rva = rdata_rva + _up(len(rdata), SECT_ALIGN)
    data_size = (len(data) + 15) & ~15
    bss_rva = data_rva + data_size

    # ---- addresses ----------------------------------------------------------
    B = IMAGE_BASE
    addr = {n: B + text_rva + o for n, o in asm.labels.items()}
    addr.update({n: B + rdata_rva + o for n, o in rodata_labels.items()})
    for dll, fns in imports.items():
        for i, f in enumerate(fns):
            addr[f"__imp_{f}"] = B + rdata_rva + thunks[dll][1] + 8 * i
    addr.update({n: B + data_rva + o for n, o in data_labels.items()})
    addr.update({n: B + bss_rva + o for n, o in bss_labels.items()})

    code = bytearray(asm.code)
    for off, label, addend in asm.fixups:
        if label not in addr:
            raise ValueError(f"undefined label {label}")
        rel = addr[label] + addend - (B + text_rva + off + 4)
        code[off:off + 4] = struct.pack("<i", rel)
    asm.linked = bytes(code)
    dbytes = bytearray(data)
    for off, label in data_relocs:
        dbytes[off:off + 8] = struct.pack("<Q", addr[label])

    # ---- file layout ----------------------------------------------------------
    text_raw = _up(code_len, FILE_ALIGN)
    rdata_raw = _up(len(rdata), FILE_ALIGN)
    data_raw = _up(len(dbytes), FILE_ALIGN)
    sections = [
        (b".text", text_rva, code_len, HEADERS, text_raw, 0x60000020),
        (b".rdata", rdata_rva, len(rdata), HEADERS + text_raw, rdata_raw, 0x40000040),
    ]
    data_virtual = data_size + bss_size
    if data_virtual:
        sections.append((b".data", data_rva, max(data_virtual, 1),
                         HEADERS + text_raw + rdata_raw if data_raw else 0, data_raw, 0xC0000040))
    size_of_image = _up((sections[-1][1] + sections[-1][2]), SECT_ALIGN)

    dos = b"MZ" + b"\0" * 58 + struct.pack("<I", 0x40)
    coff = b"PE\0\0" + struct.pack("<HHIIIHH", 0x8664, len(sections), 0, 0, 0, 240, 0x0022)
    opt = struct.pack("<HBBIIIIIQ", 0x20B, 14, 0, text_raw, rdata_raw + data_raw, bss_size,
                      addr[entry] - B, text_rva, B)
    opt += struct.pack("<IIHHHHHHIIIIHHQQQQII", SECT_ALIGN, FILE_ALIGN, 6, 0, 0, 0, 6, 0, 0,
                       size_of_image, HEADERS, 0, 3, 0x8100, stack_reserve, 0x1000, 0x100000, 0x1000, 0, 16)
    dirs = [(0, 0)] * 16
    dirs[1] = (rdata_rva + idt_off, idt_size)
    dirs[12] = (rdata_rva + first_iat, iat_total + 8 * 0)
    opt += b"".join(struct.pack("<II", a, b) for a, b in dirs)
    sect = b""
    for name, rva, vsize, raw_ptr, raw_size, flags in sections:
        sect += struct.pack("<8sIIIIIIHHI", name, vsize, rva, raw_size, raw_ptr, 0, 0, 0, 0, flags)
    hdr = dos + coff + opt + sect
    hdr += b"\0" * (HEADERS - len(hdr))
    body = bytes(code) + b"\0" * (text_raw - code_len)
    body += bytes(rdata) + b"\0" * (rdata_raw - len(rdata))
    if data_raw:
        body += bytes(dbytes) + b"\0" * (data_raw - len(dbytes))
    return hdr + body, addr
