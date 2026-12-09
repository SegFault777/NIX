#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Compile tests/cases for another target, run the programs and compare their output.

    python3 tests/run_targets.py TARGET [case ...]

Linux targets run natively or under qemu-user; Windows programs and freestanding
images run in the Unicorn emulator (tests/emu.py).
"""
import glob
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "compiler"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from nixc.targets import resolve  # noqa: E402
from nixc.driver import runner_for  # noqa: E402

# cases that need an operating system service the target cannot provide
SKIP = {"x86_64-unknown-none": {"arena", "syscall"}}      # need argc or raw system calls


def run_case(target, src, exe, stdin=b""):
    if target.os == "windows":
        import emu
        return emu.run_pe(exe, stdin=stdin).out
    if target.os == "none":
        import emu
        return emu.run_flat_elf(exe, stdin=stdin).out
    runner = runner_for(target)
    if runner is None:
        raise RuntimeError(f"no way to run {target.triple} programs here")
    r = subprocess.run(runner + [exe], input=stdin, capture_output=True, timeout=60)
    return r.stdout


def main(argv):
    target = resolve(argv[1])
    only = set(argv[2:])
    ok = bad = skipped = 0
    tmp = tempfile.mkdtemp()
    for src in sorted(glob.glob(os.path.join(ROOT, "tests", "cases", "*.nix"))):
        name = os.path.basename(src)[:-4]
        exp = src[:-4] + ".out"
        if not os.path.exists(exp) or (only and name not in only):
            continue
        if name in SKIP.get(target.triple, ()):
            skipped += 1
            continue
        exe = os.path.join(tmp, name + target.suffix)
        r = subprocess.run([sys.executable, os.path.join(ROOT, "bin", "nixc"), "--target", target.triple,
                            "-I", os.path.join(ROOT, "tests", "cases", "lib"), src, "-o", exe],
                           capture_output=True, text=True)
        if r.returncode:
            print(f"COMPILE FAIL {name}: {r.stderr.strip()[:160]}")
            bad += 1
            continue
        try:
            out = run_case(target, src, exe)
        except Exception as e:  # noqa: BLE001
            print(f"RUN FAIL {name}: {str(e)[:160]}")
            bad += 1
            continue
        if target.ptr_bits == 32 and os.path.exists(src[:-4] + ".out32"):
            exp = src[:-4] + ".out32"             # output that depends on the pointer size
        if out == open(exp, "rb").read():
            ok += 1
        else:
            print(f"DIFF {name}: got {out[:70]!r}")
            bad += 1
    print(f"{target.triple}: {ok} passed, {bad} failed, {skipped} skipped")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
