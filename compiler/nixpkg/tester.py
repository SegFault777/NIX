# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""`nix test`: every tests/*.nix is a program; it passes if it exits with
status 0 and (when tests/<name>.out exists) prints exactly that text."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from nixc.driver import compile_program
from nixc.errors import NixError

from .project import run_program


def run_tests(project, plan, filt=None, update=False):
    tests = sorted((project.root / "tests").glob("*.nix"))
    if filt:
        tests = [t for t in tests if filt in t.stem]
    if not tests:
        print("no tests found (put programs in tests/*.nix)", file=sys.stderr)
        return 0 if not filt else 1
    passed = failed = 0
    print(f"running {len(tests)} test(s)", file=sys.stderr)
    with tempfile.TemporaryDirectory() as tmp:
        for t in tests:
            t0 = time.time()
            exe = Path(tmp) / (t.stem + (".elf" if os.name == "nt" else ""))
            try:
                cg = compile_program(str(t), (), project.manifest.edition, plan.packages, plan.editions)
                image, _, _ = cg.build()
            except NixError as e:
                print(f"test {t.stem} ... FAILED (does not compile)\n    {e}", file=sys.stderr)
                failed += 1
                continue
            exe.write_bytes(image)
            exe.chmod(0o755)
            expect = t.with_suffix(".out")
            if os.name == "nt":
                rc = run_program(exe)
                out = None
            else:
                p = subprocess.run([str(exe)], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                                   timeout=60)
                rc, out = p.returncode, p.stdout
            if update and out is not None:
                expect.write_text(out, encoding="utf-8")
            ok = rc == 0 and (out is None or not expect.is_file() or expect.read_text(encoding="utf-8") == out)
            if ok:
                print(f"test {t.stem} ... ok ({time.time() - t0:.2f}s)", file=sys.stderr)
                passed += 1
            else:
                why = f"exit status {rc}" if rc != 0 else "output differs from " + expect.name
                print(f"test {t.stem} ... FAILED ({why})", file=sys.stderr)
                if rc == 0 and out is not None:
                    print("---- expected\n" + expect.read_text(encoding="utf-8") + "---- actual\n" + out,
                          file=sys.stderr)
                failed += 1
    print(f"\ntest result: {'ok' if not failed else 'FAILED'}. {passed} passed; {failed} failed",
          file=sys.stderr)
    return 1 if failed else 0
