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


def compile_program(path, include_dirs=(), edition=EDITION, packages=None, package_editions=None):
    """Run the full pipeline; returns the finished CodeGen.  `packages` maps a
    package name to the directory holding its modules (see `nix build`)."""
    prog = Loader(nix_home(), include_dirs, edition, packages, package_editions).load_entry(path)
    Sema(prog).run()
    return CodeGen(prog).generate()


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
    ap.add_argument("--version", action="store_true")
    args = ap.parse_args(argv)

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
        cg = compile_program(args.input, args.include, args.edition, packages)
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
    out = Path(args.output or Path(args.input).with_suffix(".elf" if os.name == "nt" else ""))
    out.write_bytes(image)
    try:
        out.chmod(0o755)
    except OSError:
        pass
    if args.run:
        return run_executable(out)
    return 0


def run_executable(path):
    """Run a produced ELF.  On Windows it is started through WSL."""
    path = Path(path).resolve()
    if os.name == "nt":
        try:
            wsl_path = subprocess.check_output(["wsl", "wslpath", "-a", str(path)],
                                               text=True).strip()
            return subprocess.call(["wsl", wsl_path])
        except (OSError, subprocess.CalledProcessError):
            print("nixc: NIX produces Linux ELF programs; install WSL to run them on Windows",
                  file=sys.stderr)
            return 1
    return subprocess.call([str(path)])
