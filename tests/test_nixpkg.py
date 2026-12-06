# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Integration tests for the `nix` project tool (new, build, run, test, fmt,
add, update, publish, lock file, resolution, checksums, editions)."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "compiler"))

from nixpkg import cli, manifest, semver, toml     # noqa: E402
from nixpkg.registry import make_archive           # noqa: E402

LINUX = sys.platform.startswith("linux")


def nix(*argv, cwd=None):
    """Run the CLI in-process; returns (exit status, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    args = (["-C", str(cwd)] if cwd else []) + list(argv)
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli.main(args)
    return rc, out.getvalue(), err.getvalue()


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.reg = self.dir / "registry"
        os.environ["NIX_REGISTRY"] = str(self.reg)
        os.environ["NIX_CACHE"] = str(self.dir / "cache")

    def tearDown(self):
        self.tmp.cleanup()

    def lib(self, name, version, body="pub proc value() -> i64 is\n    return 1\nend\n", deps="",
            edition="2612d", sub=None):
        d = self.dir / f"{name}-{version}"
        rc, _, e = nix("new", name, "--lib", cwd=self.dir)
        if not (self.dir / name).exists():
            self.fail(e)
        (self.dir / name).rename(d)
        (d / "nix.toml").write_text(
            f'[package]\nname = "{name}"\nversion = "{version}"\nedition = "{edition}"\n'
            f'license = "GPL-3.0-or-later"\n\n[dependencies]\n{deps}\n', encoding="utf-8")
        (d / "src" / "lib.nix").write_text(body, encoding="utf-8")
        for t in (d / "tests").glob("*"):
            t.unlink()
        for rel, text in (sub or {}).items():
            (d / "src" / rel).write_text(text, encoding="utf-8")
        return d

    def publish(self, d):
        rc, _, err = nix("--registry", str(self.reg), "publish", cwd=d)
        self.assertEqual(rc, 0, err)

    def app(self, deps, main=None):
        rc, _, err = nix("new", "app", cwd=self.dir)
        self.assertEqual(rc, 0, err)
        d = self.dir / "app"
        text = (d / "nix.toml").read_text().replace("[dependencies]\n", "[dependencies]\n" + deps)
        (d / "nix.toml").write_text(text)
        if main:
            (d / "src" / "main.nix").write_text(main)
        return d


class BasicTests(Env):
    def test_new_build_run_test(self):
        rc, _, err = nix("new", "hello", cwd=self.dir)
        self.assertEqual(rc, 0, err)
        d = self.dir / "hello"
        self.assertTrue((d / "src" / "main.nix").is_file())
        rc, _, err = nix("build", cwd=d)
        self.assertEqual(rc, 0, err)
        exe = d / "target" / "bin" / "hello"
        self.assertTrue(exe.is_file())
        # second build is up to date
        self.assertIn("Fresh", nix("build", cwd=d)[2])
        if LINUX:
            self.assertEqual(subprocess.run([str(exe)], capture_output=True, text=True).stdout,
                             "Hello from hello!\n")
            rc, _, err = nix("test", cwd=d)
            self.assertEqual(rc, 0, err)
            self.assertIn("1 passed", err)
        nix("clean", cwd=d)
        self.assertFalse((d / "target").exists())

    def test_invalid_names(self):
        for bad in ("Hello", "1abc", "ix", "a-b", "main"):
            rc, _, err = nix("new", bad, cwd=self.dir)
            self.assertNotEqual(rc, 0, bad)
        rc, _, err = nix("new", "hello", cwd=self.dir)
        self.assertEqual(nix("new", "hello", cwd=self.dir)[0], 1)

    def test_compile_error_is_reported(self):
        nix("new", "bad", cwd=self.dir)
        d = self.dir / "bad"
        (d / "src" / "main.nix").write_text("proc main() -> i32 is\n    return nope\nend\n")
        rc, _, err = nix("build", cwd=d)
        self.assertEqual(rc, 1)
        self.assertIn("unknown name 'nope'", err)

    def test_library_check_and_modules(self):
        d = self.lib("mathx", "1.0.0", sub={"extra.nix": "pub proc triple(x: i64) -> i64 is\n    return x * 3\nend\n"})
        rc, _, err = nix("build", cwd=d)
        self.assertEqual(rc, 0, err)
        self.assertIn("Checking", err)
        (d / "src" / "extra.nix").write_text("pub proc triple(x: i64) -> i64 is\n    return nope\nend\n")
        self.assertEqual(nix("check", cwd=d)[0], 1)

    def test_run_passes_arguments_and_status(self):
        if not LINUX:
            self.skipTest("needs Linux")
        d = self.app("", 'use ix.io\n\nproc main(argc: i32, argv: ^^u8) -> i32 is\n    io.print_i64(argc)\n    io.putc(\'\\n\')\n    return 7\nend\n')
        rc, out, err = nix("run", "--", "a", "b", cwd=d)
        self.assertEqual(rc, 7, err)

    def test_multiple_binaries(self):
        d = self.app("")
        (d / "src" / "bin").mkdir()
        (d / "src" / "bin" / "tool.nix").write_text("proc main() -> i32 is\n    return 3\nend\n")
        rc, _, err = nix("build", cwd=d)
        self.assertEqual(rc, 0, err)
        self.assertTrue((d / "target" / "bin" / "tool").is_file())
        self.assertTrue((d / "target" / "bin" / "app").is_file())
        if LINUX:
            self.assertEqual(nix("run", "--bin", "tool", cwd=d)[0], 3)
            self.assertEqual(nix("run", cwd=d)[0], 1)         # ambiguous


class DependencyTests(Env):
    def test_registry_resolution_lock_and_update(self):
        for v in ("1.0.0", "1.1.0"):
            self.publish(self.lib("mathx", v, f"pub proc value() -> i64 is\n    return {v.replace('.', '')}\nend\n"))
        self.publish(self.lib("mathx", "2.0.0"))
        d = self.app('mathx = "^1.0"\n', 'use ix.io\nuse mathx\n\nproc main() -> i32 is\n    io.print_i64(mathx.value())\n    io.putc(\'\\n\')\n    return 0\nend\n')
        rc, _, err = nix("build", cwd=d)
        self.assertEqual(rc, 0, err)
        lock = (d / "nix.lock").read_text()
        self.assertIn('name = "mathx"', lock)
        self.assertIn('version = "1.1.0"', lock)
        self.assertIn("sha256:", lock)
        if LINUX:
            out = subprocess.run([str(d / "target/bin/app")], capture_output=True, text=True).stdout
            self.assertEqual(out, "110\n")
        # a newer compatible release does not change the locked build ...
        self.publish(self.lib("mathx", "1.2.0", "pub proc value() -> i64 is\n    return 120\nend\n"))
        nix("build", cwd=d)
        self.assertIn('version = "1.1.0"', (d / "nix.lock").read_text())
        self.assertEqual(nix("build", "--locked", cwd=d)[0], 0)
        # ... until `nix update`
        self.assertEqual(nix("update", cwd=d)[0], 0)
        self.assertIn('version = "1.2.0"', (d / "nix.lock").read_text())
        rc, out, _ = nix("tree", cwd=d)
        self.assertIn("mathx v1.2.0 (registry)", out)

    def test_locked_fails_when_manifest_changed(self):
        self.publish(self.lib("mathx", "1.0.0"))
        d = self.app("")
        self.assertEqual(nix("build", cwd=d)[0], 0)
        text = (d / "nix.toml").read_text().replace("[dependencies]\n", '[dependencies]\nmathx = "^1"\n')
        (d / "nix.toml").write_text(text)
        rc, _, err = nix("build", "--locked", cwd=d)
        self.assertEqual(rc, 1)
        self.assertIn("out of date", err)
        self.assertEqual(nix("build", cwd=d)[0], 0)

    def test_transitive_and_conflicting_requirements(self):
        self.publish(self.lib("util", "1.0.0"))
        self.publish(self.lib("util", "2.0.0"))
        self.publish(self.lib("a", "1.0.0", deps='util = "^1"\n'))
        self.publish(self.lib("b", "1.0.0", deps='util = "^2"\n'))
        d = self.app('a = "1"\n')
        rc, _, err = nix("build", cwd=d)
        self.assertEqual(rc, 0, err)
        self.assertIn('name = "util"', (d / "nix.lock").read_text())
        self.assertIn("util v1.0.0", nix("tree", cwd=d)[1])
        text = (d / "nix.toml").read_text().replace('a = "1"\n', 'a = "1"\nb = "1"\n')
        (d / "nix.toml").write_text(text)
        rc, _, err = nix("build", cwd=d)
        self.assertEqual(rc, 1)
        self.assertIn("no version of 'util' satisfies all requirements", err)

    def test_path_dependencies(self):
        lib = self.lib("util", "0.3.0", "pub proc value() -> i64 is\n    return 33\nend\n")
        d = self.app(f'util = {{ path = "{lib}" }}\n',
                     'use ix.io\nuse util\n\nproc main() -> i32 is\n    io.print_i64(util.value())\n    io.putc(\'\\n\')\n    return 0\nend\n')
        rc, _, err = nix("build", cwd=d)
        self.assertEqual(rc, 0, err)
        self.assertIn("path+", (d / "nix.lock").read_text())
        if LINUX:
            self.assertEqual(subprocess.run([str(d / "target/bin/app")], capture_output=True, text=True).stdout, "33\n")
        # requirement not met by the path package
        text = (d / "nix.toml").read_text().replace(f'util = {{ path = "{lib}" }}', f'util = {{ path = "{lib}", version = "^1" }}')
        (d / "nix.toml").write_text(text)
        self.assertIn("does not satisfy", nix("build", cwd=d)[2])

    def test_add_and_remove(self):
        self.publish(self.lib("mathx", "1.4.2"))
        d = self.app("")
        rc, _, err = nix("add", "mathx", cwd=d)
        self.assertEqual(rc, 0, err)
        self.assertIn('mathx = "^1.4.2"', (d / "nix.toml").read_text())
        self.assertEqual(nix("add", "nothere", cwd=d)[0], 1)
        self.assertEqual(nix("remove", "mathx", cwd=d)[0], 0)
        self.assertNotIn("mathx", (d / "nix.toml").read_text())
        self.assertEqual(nix("remove", "mathx", cwd=d)[0], 1)
        # a failing `add` leaves the manifest untouched
        before = (d / "nix.toml").read_text()
        self.assertEqual(nix("add", "mathx@^9", cwd=d)[0], 1)
        self.assertEqual((d / "nix.toml").read_text(), before)

    def test_checksum_mismatch_is_detected(self):
        self.publish(self.lib("mathx", "1.0.0"))
        d = self.app('mathx = "1"\n')
        archive = self.reg / "mathx" / "mathx-1.0.0.nixpkg"
        data = bytearray(archive.read_bytes())
        data[-12] ^= 0xFF
        archive.write_bytes(bytes(data))
        rc, _, err = nix("build", cwd=d)
        self.assertEqual(rc, 1)
        self.assertIn("checksum mismatch", err)

    def test_publish_twice_and_deterministic_archives(self):
        lib = self.lib("mathx", "1.0.0")
        m = manifest.load(lib)
        self.assertEqual(make_archive(m)[1], make_archive(m)[1])
        self.publish(lib)
        rc, _, err = nix("--registry", str(self.reg), "publish", cwd=lib)
        self.assertEqual(rc, 1)
        self.assertIn("already published", err)
        index = json.loads((self.reg / "mathx" / "index.json").read_text())
        self.assertEqual(index["versions"][0]["version"], "1.0.0")
        self.assertIn("mathx", nix("--registry", str(self.reg), "search", cwd=self.dir)[1])

    def test_dev_dependencies_only_for_tests(self):
        self.publish(self.lib("helper", "1.0.0", "pub proc value() -> i64 is\n    return 5\nend\n"))
        d = self.app("")
        text = (d / "nix.toml").read_text() + '\n[dev-dependencies]\nhelper = "1"\n'
        (d / "nix.toml").write_text(text)
        (d / "tests" / "basic.nix").write_text('use ix.io\nuse helper\n\nproc main() -> i32 is\n    io.print_i64(helper.value())\n    io.putc(\'\\n\')\n    return 0\nend\n')
        (d / "tests" / "basic.out").write_text("5\n")
        self.assertEqual(nix("build", cwd=d)[0], 0)
        if LINUX:
            rc, _, err = nix("test", cwd=d)
            self.assertEqual(rc, 0, err)
        (d / "src" / "main.nix").write_text('use helper\n\nproc main() -> i32 is\n    return cast(i32, helper.value())\nend\n')
        self.assertEqual(nix("build", cwd=d)[0], 1)       # not available to the program itself

    def test_visibility_and_editions_across_packages(self):
        # a dependency written for edition 2612c may use `alignof` as a name
        old = self.lib("oldlib", "1.0.0", "pub proc get() -> i64 is\n    val alignof: i64 = 6\n    return alignof * 7\nend\n"
                       "proc hidden() -> i64 is\n    return 1\nend\n", edition="2612c")
        d = self.app(f'oldlib = {{ path = "{old}" }}\n',
                     'use ix.io\nuse oldlib\n\nproc main() -> i32 is\n    io.print_i64(oldlib.get())\n    io.putc(\'\\n\')\n    return 0\nend\n')
        rc, _, err = nix("build", cwd=d)
        self.assertEqual(rc, 0, err)
        (d / "src" / "main.nix").write_text('use oldlib\n\nproc main() -> i32 is\n    return cast(i32, oldlib.hidden())\nend\n')
        rc, _, err = nix("build", cwd=d)
        self.assertEqual(rc, 1)
        self.assertIn("is private to module", err)


class FmtTests(Env):
    def test_fmt_check_and_write(self):
        d = self.app("")
        messy = "proc main()->i32 is\nreturn  0\nend\n"
        (d / "src" / "main.nix").write_text(messy)
        rc, out, err = nix("fmt", "--check", cwd=d)
        self.assertEqual(rc, 1)
        self.assertIn("would reformat", out)
        self.assertEqual((d / "src" / "main.nix").read_text(), messy)
        rc, out, _ = nix("fmt", "--diff", cwd=d)
        self.assertIn("+    return 0", out)
        self.assertEqual(nix("fmt", cwd=d)[0], 0)
        self.assertEqual((d / "src" / "main.nix").read_text(), "proc main() -> i32 is\n    return 0\nend\n")
        self.assertEqual(nix("fmt", "--check", cwd=d)[0], 0)

    def test_fmt_reports_unformattable_files(self):
        d = self.app("")
        (d / "src" / "main.nix").write_text("val x = $\n")
        self.assertEqual(nix("fmt", cwd=d)[0], 1)


class UnitTests(unittest.TestCase):
    def test_semver(self):
        V, R = semver.Version, semver.Req
        self.assertTrue(R("^1.2").matches(V("1.9.0")))
        self.assertFalse(R("^1.2").matches(V("2.0.0")))
        self.assertTrue(R("^0.2.3").matches(V("0.2.9")))
        self.assertFalse(R("^0.2.3").matches(V("0.3.0")))
        self.assertTrue(R(">=1.2, <1.5").matches(V("1.4.9")))
        self.assertFalse(R("~1.2.3").matches(V("1.3.0")))
        self.assertFalse(R("^1.0").matches(V("1.0.0-rc1")))
        self.assertEqual(sorted([V("1.0.0"), V("1.0.0-rc1"), V("0.9.9")])[0], V("0.9.9"))
        with self.assertRaises(semver.VersionError):
            V("one.two")

    def test_toml(self):
        t = toml.loads('[package]\nname = "x" # c\nlist = [1,\n 2]\n[deps]\na = { path = "p", version = "1" }\n')
        self.assertEqual(t["package"]["list"], [1, 2])
        self.assertEqual(t["deps"]["a"]["path"], "p")
        with self.assertRaises(toml.TomlError):
            toml.loads("oops")


if __name__ == "__main__":
    unittest.main()
