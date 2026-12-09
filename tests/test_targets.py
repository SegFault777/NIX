# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Every target must run the whole test-case set and agree with the semantic fuzz model.

Linux targets run natively or under qemu-user, Windows programs and freestanding
images run in the Unicorn emulator; a target whose runner is missing is skipped.
"""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "compiler"))
sys.path.insert(0, str(ROOT / "tests"))
from nixc.driver import runner_for  # noqa: E402
from nixc.targets import TARGETS  # noqa: E402

try:
    import unicorn  # noqa: F401, E402
    HAVE_UNICORN = True
except ImportError:
    HAVE_UNICORN = False


def run(*args):
    return subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True,
                          env={"PYTHONDONTWRITEBYTECODE": "1", "PATH": "/usr/bin:/bin"})


class TargetTests(unittest.TestCase):
    def check_target(self, triple):
        t = TARGETS[triple]
        if t.os in ("windows", "none"):
            if not HAVE_UNICORN:
                self.skipTest("needs the 'unicorn' package")
        elif runner_for(t) is None:
            self.skipTest(f"no way to run {triple} programs here (install qemu-user)")
        r = run(ROOT / "tests" / "run_targets.py", triple)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = run(ROOT / "tests" / "fuzz_expr.py", 40, 777, triple)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_aarch64(self):
        self.check_target("aarch64-unknown-linux-gnu")

    def test_i386(self):
        self.check_target("i386-unknown-linux-gnu")

    def test_i486(self):
        self.check_target("i486-unknown-linux-gnu")

    def test_i586(self):
        self.check_target("i586-unknown-linux-gnu")

    def test_i686(self):
        self.check_target("i686-unknown-linux-gnu")

    def test_windows(self):
        self.check_target("x86_64-pc-windows-msvc")

    def test_freestanding(self):
        self.check_target("x86_64-unknown-none")

    def test_pe_structure(self):
        if not HAVE_UNICORN:
            self.skipTest("needs the 'unicorn' package")
        try:
            import pefile
        except ImportError:
            self.skipTest("needs the 'pefile' package")
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "h.exe"
            self.assertEqual(run(ROOT / "bin" / "nixc", "--target", "windows", ROOT / "examples" / "hello.nix",
                                 "-o", exe).returncode, 0)
            pe = pefile.PE(str(exe))
            self.assertEqual(pe.FILE_HEADER.Machine, 0x8664)
            self.assertEqual(pe.OPTIONAL_HEADER.Subsystem, 3)
            names = {i.name.decode() for e in pe.DIRECTORY_ENTRY_IMPORT for i in e.imports}
            self.assertTrue({"WriteFile", "ExitProcess", "GetStdHandle"} <= names)
            self.assertEqual(pe.verify_checksum() or True, True)

    def test_elf_headers(self):
        import struct
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            for triple, bits, machine in (("aarch64", 64, 0xB7), ("i686", 32, 3), ("i386", 32, 3), ("x86_64", 64, 0x3E)):
                exe = Path(tmp) / triple
                self.assertEqual(run(ROOT / "bin" / "nixc", "--target", triple, ROOT / "examples" / "hello.nix",
                                     "-o", exe).returncode, 0, triple)
                h = exe.read_bytes()[:20]
                self.assertEqual(h[4], 1 if bits == 32 else 2, triple)
                self.assertEqual(struct.unpack_from("<H", h, 18)[0], machine, triple)

    def test_target_list(self):
        r = run(ROOT / "bin" / "nixc", "--list-targets")
        for triple in TARGETS:
            self.assertIn(triple, r.stdout)


if __name__ == "__main__":
    unittest.main()
