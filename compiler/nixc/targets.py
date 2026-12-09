# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Compilation targets (`nixc --target TRIPLE`).

A target is the combination of an instruction set (`arch`), an operating
system interface (`os`) and an executable file format (`fmt`).  All targets
are little endian.
"""


class Target:
    def __init__(self, triple, arch, os, fmt, ptr_bits, cpu=None, doc=""):
        self.triple, self.arch, self.os, self.fmt = triple, arch, os, fmt
        self.ptr_bits, self.cpu, self.doc = ptr_bits, cpu, doc
        # stack-machine backends: size of one pushed argument and offset of the first one
        self.arg_slot = 16 if arch == "aarch64" else 8
        self.arg_base = 16 if arch == "aarch64" else 8

    @property
    def ptr_size(self):
        return self.ptr_bits // 8

    @property
    def suffix(self):
        return {"pe": ".exe"}.get(self.fmt, "")

    def __repr__(self):
        return self.triple


_ALL = [
    Target("x86_64-unknown-linux-gnu", "x86_64", "linux", "elf64", 64, doc="Linux, static ELF, raw system calls (default)"),
    Target("x86_64-unknown-none", "x86_64", "none", "elf64", 64, doc="freestanding: no operating system, ELF image for loaders and emulators"),
    Target("x86_64-pc-windows-msvc", "x86_64", "windows", "pe", 64, doc="Windows, PE32+ console program importing kernel32"),
    Target("i386-unknown-linux-gnu", "x86", "linux", "elf32", 32, "i386", "32-bit x86, Intel 80386 instruction set"),
    Target("i486-unknown-linux-gnu", "x86", "linux", "elf32", 32, "i486", "32-bit x86, 80486 (adds bswap, cmpxchg, xadd)"),
    Target("i586-unknown-linux-gnu", "x86", "linux", "elf32", 32, "i586", "32-bit x86, Pentium (adds cpuid, rdtsc, cmpxchg8b)"),
    Target("i686-unknown-linux-gnu", "x86", "linux", "elf32", 32, "i686", "32-bit x86, Pentium Pro (adds cmov)"),
    Target("aarch64-unknown-linux-gnu", "aarch64", "linux", "elf64", 64, doc="64-bit ARM, Linux, static ELF, raw system calls"),
]
TARGETS = {t.triple: t for t in _ALL}
DEFAULT = TARGETS["x86_64-unknown-linux-gnu"]

ALIASES = {
    "x86_64": "x86_64-unknown-linux-gnu", "x86_64-linux": "x86_64-unknown-linux-gnu",
    "x86_64-linux-gnu": "x86_64-unknown-linux-gnu", "amd64": "x86_64-unknown-linux-gnu",
    "none": "x86_64-unknown-none", "x86_64-none": "x86_64-unknown-none",
    "windows": "x86_64-pc-windows-msvc", "x86_64-windows": "x86_64-pc-windows-msvc",
    "x86_64-pc-windows": "x86_64-pc-windows-msvc",
    "i386": "i386-unknown-linux-gnu", "i486": "i486-unknown-linux-gnu",
    "i586": "i586-unknown-linux-gnu", "i686": "i686-unknown-linux-gnu",
    "aarch64": "aarch64-unknown-linux-gnu", "arm64": "aarch64-unknown-linux-gnu",
    "aarch64-linux": "aarch64-unknown-linux-gnu",
}


def resolve(name):
    """Target for a triple or alias; raises ValueError for unknown names."""
    if name is None:
        return DEFAULT
    name = ALIASES.get(name, name)
    if name in TARGETS:
        return TARGETS[name]
    raise ValueError(f"unknown target '{name}'; supported: " + ", ".join(TARGETS))


# x86-64 Linux system call numbers are the portable `syscall(...)` interface of
# NIX.  Other targets translate the numbers libix needs.
SYSCALLS = {"read": 0, "write": 1, "mmap": 9, "munmap": 11, "getpid": 39, "kill": 62,
            "clock_gettime": 228, "exit_group": 231}
LINUX_I386 = {0: 3, 1: 4, 9: 192, 11: 91, 39: 20, 62: 37, 228: 403, 231: 252}   # mmap2, clock_gettime64
LINUX_AARCH64 = {0: 63, 1: 64, 9: 222, 11: 215, 39: 172, 62: 129, 228: 113, 231: 94}


def target_source(t):
    """Text of the synthetic module `ix.target` for target `t`."""
    arch = {"x86_64": 1, "x86": 2, "aarch64": 3}[t.arch]
    os = {"none": 0, "linux": 1, "windows": 2}[t.os]
    return f"""-- Generated: properties of the compilation target ({t.triple}).
module ix.target

pub const ARCH_X86_64: i32 = 1
pub const ARCH_X86: i32 = 2
pub const ARCH_AARCH64: i32 = 3
pub const OS_NONE: i32 = 0
pub const OS_LINUX: i32 = 1
pub const OS_WINDOWS: i32 = 2

pub const ARCH: i32 = {arch}
pub const OS: i32 = {os}
pub const PTR_BITS: i32 = {t.ptr_bits}
pub const PTR_SIZE: i32 = {t.ptr_size}
pub const CPU_LEVEL: i32 = {({"i386": 3, "i486": 4, "i586": 5, "i686": 6}.get(t.cpu, 0))}
"""
