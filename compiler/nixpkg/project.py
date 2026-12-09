# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""A NIX project: dependency planning and building."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from nixc import version as nixc_version
from nixc.driver import compile_program
from nixc.errors import NixError

from . import lock as lockfile
from . import manifest as mf
from .registry import Registry, default_cache
from .resolver import ResolveError, materialize, resolve


class BuildError(Exception):
    pass


def status(verb, message):
    print(f"{verb:>12} {message}", file=sys.stderr)


def human(n):
    return f"{n} B" if n < 1024 else f"{n / 1024:.1f} KiB"


class Plan:
    def __init__(self, pkgs, reachable, root_name):
        self.pkgs = pkgs
        self.reachable = reachable            # names used by this build (incl. root)
        self.root_name = root_name

    @property
    def packages(self):
        return {n: str(self.pkgs[n].src) for n in self.reachable}

    @property
    def editions(self):
        return {n: self.pkgs[n].edition for n in self.reachable if self.pkgs[n].edition}


class Project:
    def __init__(self, root, registry=None, cache=None, target=None):
        self.root = Path(root)
        self.manifest = mf.load(self.root)
        from nixc.targets import resolve
        self.triple = resolve(target or self.manifest.target)
        self.registry = Registry(registry)
        self.cache = Path(cache) if cache else default_cache()
        self.target = self.root / "target"

    # ---- planning ------------------------------------------------------
    def plan(self, locked=False, dev=False, update=None, quiet=False):
        """Resolve dependencies, fetch them and keep nix.lock current.
        `update`: None (keep locked versions), or a collection of names ("*" = all)."""
        prev = lockfile.read(self.root)
        upd = set(update or ())
        if "*" in upd:
            upd = set(prev)
        try:
            pkgs = resolve(self.manifest, self.registry, self.cache, include_dev=True,
                           locked=prev, update=upd)
            materialize(pkgs, self.registry, self.cache)
        except ResolveError as e:
            raise BuildError(str(e))
        except Exception as e:
            if e.__class__.__name__ == "RegistryError":
                raise BuildError(str(e))
            raise
        if locked:
            if not lockfile.matches(pkgs, self.root):
                raise BuildError("nix.lock is out of date and --locked was given; "
                                 "run `nix update` or `nix build` without --locked")
        elif lockfile.write(pkgs, self.root) and not quiet and len(pkgs) > 1:
            status("Locking", f"{len(pkgs) - 1} dependenc{'y' if len(pkgs) == 2 else 'ies'} in nix.lock")
        # packages used by this build
        roots = set(self.manifest.deps) | (set(self.manifest.dev_deps) if dev else set())
        reach, todo = {self.manifest.name}, list(roots)
        while todo:
            n = todo.pop()
            if n in reach or n not in pkgs:
                continue
            reach.add(n)
            todo += list(pkgs[n].deps)
        return Plan(pkgs, reach, self.manifest.name)

    # ---- compiling -----------------------------------------------------
    def compile(self, entry, plan):
        return compile_program(str(entry), (), self.manifest.edition, plan.packages, plan.editions,
                               target=self.triple)

    def fingerprint(self, entry, plan, extra=""):
        h = hashlib.sha256()
        h.update(f"{nixc_version.NIX_VERSION}|{self.manifest.edition}|{self.triple}|{extra}|{entry}".encode())
        for n in sorted(plan.reachable):
            h.update(n.encode())
            for p in sorted(Path(plan.pkgs[n].src).rglob("*.nix")):
                h.update(p.as_posix().encode())
                h.update(p.read_bytes())
        h.update((self.root / mf.MANIFEST).read_bytes())
        return h.hexdigest()

    def targets(self, only=None):
        bins = self.manifest.bins()
        if only:
            bins = [b for b in bins if b[0] == only]
            if not bins:
                raise BuildError(f"no binary named '{only}' (have: "
                                 f"{', '.join(n for n, _ in self.manifest.bins()) or 'none'})")
        return bins

    def build(self, plan, only=None, emit_asm=False, verbose=False):
        """Compile all binaries; returns [(name, path)]."""
        bins = self.targets(only)
        if not bins and not self.manifest.is_lib():
            raise BuildError("nothing to build: create src/main.nix (binary) or src/lib.nix (library)")
        from nixc.targets import DEFAULT
        out_dir = self.target / "bin" if self.triple is DEFAULT else self.target / self.triple.triple / "bin"
        out_dir.mkdir(parents=True, exist_ok=True)
        fpfile = self.target / ".fingerprints.json"
        fps = json.loads(fpfile.read_text()) if fpfile.is_file() else {}
        built = []
        for p in sorted(plan.reachable - {self.manifest.name}):
            pk = plan.pkgs[p]
            status("Compiling" if False else "Using", f"{p} v{pk.version} ({pk.source})") if verbose else None
        for name, entry in bins:
            suffix = self.triple.suffix or (".elf" if os.name == "nt" or self.triple.os == "none" else "")
            exe = out_dir / (name + suffix)
            fp = self.fingerprint(entry, plan, f"asm={emit_asm}")
            if exe.is_file() and fps.get(name) == fp:
                status("Fresh", f"{name} v{self.manifest.version} ({human(exe.stat().st_size)})")
                built.append((name, exe))
                continue
            t0 = time.time()
            status("Compiling", f"{name} v{self.manifest.version} ({self.root})")
            cg = self.compile(entry, plan)
            if emit_asm:
                (out_dir / f"{name}.s").write_text(cg.assembly_text(), encoding="utf-8")
            image, _, _ = cg.build()
            exe.write_bytes(image)
            try:
                exe.chmod(0o755)
            except OSError:
                pass
            fps[name] = fp
            built.append((name, exe))
            status("Finished", f"{exe.relative_to(self.root)} ({human(len(image))}) in {time.time() - t0:.2f}s")
        if self.manifest.is_lib():
            self.check_library(plan)
        fpfile.write_text(json.dumps(fps, indent=1))
        return built

    def check(self, plan):
        for name, entry in self.manifest.bins():
            status("Checking", f"{name} v{self.manifest.version}")
            self.compile(entry, plan).build()
        if self.manifest.is_lib():
            self.check_library(plan)
        status("Finished", "no errors")

    def check_library(self, plan):
        mods = self.manifest.modules()
        if not mods:
            return
        status("Checking", f"library {self.manifest.name} ({len(mods)} module(s))")
        with tempfile.TemporaryDirectory() as tmp:
            entry = Path(tmp) / "__check.nix"
            uses = "".join(f"use {'.'.join(m)} as m{i}\n" for i, m in enumerate(mods))
            entry.write_text(uses + "\nproc main() -> i32 is\n    return 0\nend\n", encoding="utf-8")
            compile_program(str(entry), (), nixc_version.EDITION, plan.packages, plan.editions,
                            target=self.triple).build()

    def clean(self):
        if self.target.exists():
            shutil.rmtree(self.target)
            status("Removed", str(self.target))


def run_program(exe, args=()):
    exe = Path(exe).resolve()
    if os.name == "nt":
        try:
            path = subprocess.check_output(["wsl", "wslpath", "-a", str(exe)], text=True).strip()
            return subprocess.call(["wsl", path, *args])
        except (OSError, subprocess.CalledProcessError):
            print("nix: NIX programs are Linux executables; install WSL to run them on Windows",
                  file=sys.stderr)
            return 1
    return subprocess.call([str(exe), *args])


def compile_error_text(e):
    return str(e)
