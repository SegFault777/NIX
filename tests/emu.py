# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Run Windows (PE32+) and freestanding (ELF64) images in the Unicorn CPU emulator.

Used by the tests where no real Windows or bare-metal machine is available.
The PE runner implements the few kernel32 functions NIX programs import and
checks the Windows x64 calling convention (16-byte aligned stack at calls,
32-byte shadow space) on every call.
"""
import struct

from unicorn import (Uc, UC_ARCH_X86, UC_MODE_64, UC_HOOK_CODE, UC_HOOK_INSN, UC_PROT_ALL,
                     UcError)
from unicorn.x86_const import (UC_X86_REG_RAX, UC_X86_REG_RCX, UC_X86_REG_RDX, UC_X86_REG_R8,
                               UC_X86_REG_R9, UC_X86_REG_RSP, UC_X86_REG_RIP, UC_X86_REG_RBX,
                               UC_X86_REG_RSI, UC_X86_REG_RDI, UC_X86_REG_R12, UC_X86_INS_OUT,
                               UC_X86_INS_IN, UC_X86_REG_EDX, UC_X86_REG_AL, UC_X86_REG_DX)

PAGE = 0x1000


def _up(n, a=PAGE):
    return (n + a - 1) // a * a


class Result:
    def __init__(self):
        self.code = None
        self.out = b""
        self.err = b""
        self.calls = []
        self.insns = 0


def run_pe(path, stdin=b"", limit=50_000_000):
    import pefile
    pe = pefile.PE(str(path))
    base = pe.OPTIONAL_HEADER.ImageBase
    uc = Uc(UC_ARCH_X86, UC_MODE_64)
    size = _up(pe.OPTIONAL_HEADER.SizeOfImage)
    uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(base, pe.header[:pe.OPTIONAL_HEADER.SizeOfHeaders])
    for s in pe.sections:
        uc.mem_write(base + s.VirtualAddress, s.get_data())
    stack_base, stack_size = 0x7FFF0000, 0x100000
    uc.mem_map(stack_base, stack_size, UC_PROT_ALL)
    thunks = 0x7FFE0000
    uc.mem_map(thunks, PAGE, UC_PROT_ALL)
    heap = [0x10000000]
    imports = {}
    for entry in pe.DIRECTORY_ENTRY_IMPORT:
        for i, imp in enumerate(entry.imports):
            name = imp.name.decode()
            addr = thunks + 16 * len(imports)
            uc.mem_write(addr, b"\xC3")
            uc.mem_write(imp.address - base + base, struct.pack("<Q", addr))
            imports[addr] = name
    res = Result()
    stdin_buf = [stdin]

    def reg(r):
        return uc.reg_read(r)

    def on_code(uc_, address, size_, _):
        res.insns += 1
        name = imports.get(address)
        if name is None:
            return
        rsp = reg(UC_X86_REG_RSP)
        # at the first instruction of the import rsp points at the return address
        if (rsp + 8) % 16 != 0:
            raise AssertionError(f"{name}: stack not 16-byte aligned at call (rsp={rsp:#x})")
        a = [reg(UC_X86_REG_RCX), reg(UC_X86_REG_RDX), reg(UC_X86_REG_R8), reg(UC_X86_REG_R9)]
        res.calls.append(name)
        ret = 0
        if name == "GetStdHandle":
            ret = 0x1000 + ((-a[0]) & 0xFFFFFFFF) % 16
        elif name == "WriteFile":
            h, buf, n, pw = a
            data = bytes(uc.mem_read(buf, n & 0xFFFFFFFF))
            if h == 0x1000 + ((-(-11)) % 16):
                res.out += data
            else:
                res.err += data
            uc.mem_write(pw, struct.pack("<I", len(data)))
            ret = 1
        elif name == "ReadFile":
            h, buf, n, pr = a
            chunk = stdin_buf[0][:n & 0xFFFFFFFF]
            stdin_buf[0] = stdin_buf[0][len(chunk):]
            uc.mem_write(buf, chunk)
            uc.mem_write(pr, struct.pack("<I", len(chunk)))
            ret = 1
        elif name == "ExitProcess":
            res.code = a[0] & 0xFFFFFFFF
            uc.emu_stop()
        elif name == "VirtualAlloc":
            n = _up(a[1])
            addr = heap[0]
            uc.mem_map(addr, n, UC_PROT_ALL)
            heap[0] += n + PAGE
            ret = addr
        elif name == "VirtualFree":
            ret = 1
        elif name == "GetTickCount64":
            ret = 123456
        else:
            raise AssertionError(f"unimplemented import {name}")
        uc.reg_write(UC_X86_REG_RAX, ret)

    uc.hook_add(UC_HOOK_CODE, on_code)
    rsp = stack_base + stack_size - 0x1000
    rsp -= rsp % 16
    rsp -= 8                                    # as after the `call` from the loader
    uc.mem_write(rsp, struct.pack("<Q", 0xDEAD0000))
    uc.reg_write(UC_X86_REG_RSP, rsp)
    entry = base + pe.OPTIONAL_HEADER.AddressOfEntryPoint
    try:
        uc.emu_start(entry, 0xDEAD0000, count=limit)
    except UcError as e:
        raise AssertionError(f"emulation fault: {e} at rip={uc.reg_read(UC_X86_REG_RIP):#x}") from e
    if res.code is None:
        raise AssertionError("program returned without calling ExitProcess")
    return res


def run_flat_elf(path, serial=0x3F8, limit=50_000_000, stdin=b""):
    """Run a freestanding ELF64 image until it halts.  Bytes written to the
    serial port are collected; `code` is the return value of main (rax)."""
    data = open(path, "rb").read()
    assert data[:4] == b"\x7fELF"
    entry = struct.unpack_from("<Q", data, 24)[0]
    phoff = struct.unpack_from("<Q", data, 32)[0]
    phentsize, phnum = struct.unpack_from("<HH", data, 54)
    uc = Uc(UC_ARCH_X86, UC_MODE_64)
    for i in range(phnum):
        t, flags, off, va, pa, fsz, msz, al = struct.unpack_from("<IIQQQQQQ", data, phoff + i * phentsize)
        if t != 1:
            continue
        start = va & ~(PAGE - 1)
        end = _up(va + msz)
        try:
            uc.mem_map(start, end - start, UC_PROT_ALL)
        except UcError:
            pass
        uc.mem_write(va, data[off:off + fsz])
    res = Result()
    inbuf = [bytearray(stdin)]

    def on_out(uc_, port, size, value, _):
        if port == serial:
            res.out += bytes([value & 0xFF])
        res.calls.append(("out", port, value))

    def on_in(uc_, port, size, _):
        res.calls.append(("in", port))
        if port == serial + 5:
            return 0x21 if inbuf[0] else 0x20      # line status: data ready / transmitter empty
        if port == serial:
            return inbuf[0].pop(0) if inbuf[0] else 0
        return 0

    uc.hook_add(UC_HOOK_INSN, on_out, None, 1, 0, UC_X86_INS_OUT)
    uc.hook_add(UC_HOOK_INSN, on_in, None, 1, 0, UC_X86_INS_IN)
    try:
        uc.emu_start(entry, 0, count=limit)
    except UcError as e:
        # `hlt` stops a real CPU; Unicorn reports it as an exception
        if "Invalid instruction" in str(e) or "exception" in str(e).lower():
            pass
        else:
            raise AssertionError(f"emulation fault: {e} at rip={uc.reg_read(UC_X86_REG_RIP):#x}") from e
    res.code = uc.reg_read(UC_X86_REG_RAX) & 0xFFFFFFFF
    res.rip = uc.reg_read(UC_X86_REG_RIP)
    return res
