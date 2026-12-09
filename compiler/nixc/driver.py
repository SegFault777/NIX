# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Command-line driver: NIX source -> assembly -> machine code -> ELF."""
import argparse
import os
import subprocess
import sys
from pathlib import Path

from .codegen import CodeGen
from .errors import NixError
from .loader import Loader
from .sema import Sema
from .version import EDITION, EDITIONS, NIX_VERSION


def nix_home():
    """Repository root (contains libix/)."""
    env = os.environ.get("NIX_HOME")
    return Path(env) if env else Path(__file__).resolve().parents[2]


def compile_program(path, include_dirs=(), edition=EDITION, packages=None, package_editions=None,
                    target=None, image_base=None, stack_size=None):
    """Run the full pipeline; returns the finished CodeGen.  `packages` maps a
    package name to the directory holding its modules (see `nix build`)."""
    from .targets import resolve
    target = target if hasattr(target, "triple") else resolve(target)
    from . import types as T
    T.configure(target.ptr_bits)
    prog = Loader(nix_home(), include_dirs, edition, packages, package_editions, target).load_entry(path)
    Sema(prog).run()
    if target.arch == "x86_64":
        cg = CodeGen(prog)
    else:
        from .stackgen import StackGen
        from .mach_a64 import A64
        from .mach_x86 import X86
        machine = A64() if target.arch == "aarch64" else X86(target.cpu)
        cg = StackGen(prog, machine)
        cg.build = lambda: _build_stack(cg, target)
        cg.assembly_text = lambda: (_ for _ in ()).throw(
            NixError(f"assembly listings are available for x86_64 targets only", 0, str(path)))
    if stack_size:
        cg.stack_size = stack_size
    if image_base:
        cg.image_base = image_base
    elif target.os == "none":
        cg.image_base = 0x100000
    return cg.generate()


def format_listing(asm, addr_base):
    lines = []
    for off, data, text in asm.listing:
        if data:
            data = asm.linked[off:off + len(data)]
            lines.append(f"{addr_base + off:08x}  {data.hex():<28}  {text}")
        else:
            lines.append(f"{addr_base + off:08x}  {'':<28}{text}")
    return "\n".join(lines) + "\n"


def build(path, output, include_dirs=()):
    """Compile `path` to an ELF executable at `output`. Returns the CodeGen."""
    cg = compile_program(path, include_dirs)
    image, _, _ = cg.build()
    out = Path(output)
    out.write_bytes(image)
    try:
        out.chmod(0o755)
    except OSError:
        pass
    return cg


def main(argv=None):
    ap = argparse.ArgumentParser(prog="nixc", description=f"NIX compiler ({NIX_VERSION})")
    ap.add_argument("input", nargs="?", help="NIX source file")
    ap.add_argument("-o", dest="output", help="output file")
    ap.add_argument("-S", "--emit-asm", action="store_true",
                    help="write NASM-syntax assembly instead of an executable")
    ap.add_argument("--listing", action="store_true",
                    help="print address / machine code / assembly for every instruction")
    ap.add_argument("--run", action="store_true", help="run the program after building (Linux)")
    ap.add_argument("-I", dest="include", action="append", default=[], help="module search directory")
    ap.add_argument("--edition", default=EDITION, help=f"language edition: {', '.join(EDITIONS)}")
    ap.add_argument("-P", "--package", action="append", default=[], metavar="NAME=DIR",
                    help="make the modules in DIR available as package NAME")
    ap.add_argument("--target", default=None, metavar="TRIPLE",
                    help="target: x86_64-unknown-linux-gnu (default), x86_64-unknown-none, "
                         "x86_64-pc-windows-msvc, i386|i486|i586|i686, aarch64-unknown-linux-gnu")
    ap.add_argument("--list-targets", action="store_true", help="list the supported targets and exit")
    ap.add_argument("--image-base", type=lambda s: int(s, 0), default=None,
                    help="freestanding targets: load address of the image (default 0x100000)")
    ap.add_argument("--stack-size", type=lambda s: int(s, 0), default=None,
                    help="freestanding targets: size of the initial stack in bytes (default 65536)")
    ap.add_argument("--version", action="store_true")
    args = ap.parse_args(argv)
    from .targets import TARGETS, resolve
    if args.list_targets:
        for t in TARGETS.values():
            print(f"{t.triple:<28} {t.doc}")
        return 0
    try:
        target = resolve(args.target)
    except ValueError as e:
        ap.error(str(e))

    if args.version:
        print(NIX_VERSION)
        return 0
    if not args.input:
        ap.error("no input file")
    if args.edition not in EDITIONS:
        ap.error(f"unsupported language edition '{args.edition}' (this compiler implements {', '.join(EDITIONS)})")
    packages = {}
    for spec in args.package:
        name, _, directory = spec.partition("=")
        packages[name] = directory
    try:
        cg = compile_program(args.input, args.include, args.edition, packages, target=target,
                             image_base=args.image_base, stack_size=args.stack_size)
        if args.emit_asm:
            text = cg.assembly_text()
            if args.output:
                Path(args.output).write_text(text, encoding="utf-8")
            else:
                sys.stdout.write(text)
            return 0
        image, asm, _ = cg.build()
    except NixError as e:
        print(e, file=sys.stderr)
        return 1
    if args.listing:
        from .elf import BASE, HDRS
        sys.stdout.write(format_listing(asm, BASE + HDRS))
        return 0
    default_ext = target.suffix or (".elf" if os.name == "nt" or target.os == "none" else "")
    out = Path(args.output or Path(args.input).with_suffix(default_ext))
    out.write_bytes(image)
    try:
        out.chmod(0o755)
    except OSError:
        pass
    if args.run:
        return run_executable(out, target)
    return 0


def _build_stack(cg, target):
    from .elfgen import link as link_elf
    bss_labels, off = {}, 0
    for name, size in cg.bss:
        off = (off + 15) & ~15
        bss_labels[name] = off
        off += size
    image, addr = link_elf(cg.m, cg.rodata, cg.rodata_labels, cg.data, cg.data_relocs, cg.data_labels,
                           bss_labels, off, target.ptr_size, cg.image_base)
    return image, cg.m, addr


def runner_for(target):
    """Command prefix that can execute programs of `target` on this machine, or None."""
    import platform
    import shutil
    host = platform.machine().lower()
    if target.os == "none":
        return None
    if target.os == "windows":
        if os.name == "nt":
            return []
        return [shutil.which(w)] if (w := shutil.which("wine64") or shutil.which("wine")) else None
    if os.name == "nt":
        return []                                   # handled through WSL
    native = {"x86_64": ("x86_64", "amd64"), "x86": ("x86_64", "amd64", "i386", "i686"),
              "aarch64": ("aarch64", "arm64")}[target.arch]
    if host in native:
        return []
    q = {"x86": "qemu-i386", "aarch64": "qemu-aarch64", "x86_64": "qemu-x86_64"}[target.arch]
    return [shutil.which(q)] if shutil.which(q) else None


def run_executable(path, target=None):
    """Run a produced program.  Foreign targets use wine / qemu-user when installed;
    ELF programs are started through WSL on Windows."""
    path = Path(path).resolve()
    if target is not None and (target.os == "none" or runner_for(target) is None):
        print(f"nixc: cannot run {target.triple} programs on this machine"
              + (" (freestanding images need an emulator or hardware)" if target.os == "none" else
                 " (install qemu-user or wine)"), file=sys.stderr)
        return 1
    if target is not None and runner_for(target):
        return subprocess.call(runner_for(target) + [str(path)])
    if os.name == "nt" and (target is None or target.os != "windows"):
        try:
            wsl_path = subprocess.check_output(["wsl", "wslpath", "-a", str(path)],
                                               text=True).strip()
            return subprocess.call(["wsl", wsl_path])
        except (OSError, subprocess.CalledProcessError):
            print("nixc: NIX produces Linux ELF programs; install WSL to run them on Windows",
                  file=sys.stderr)
            return 1
    return subprocess.call([str(path)])
