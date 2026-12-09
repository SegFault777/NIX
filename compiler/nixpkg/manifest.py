# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Reading and editing the project manifest `nix.toml`."""
import re
from pathlib import Path

from nixc.lexer import EDITIONS

from . import toml
from .semver import Req, Version, VersionError

MANIFEST = "nix.toml"
NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
RESERVED_NAMES = {"ix", "main", "lib", "test", "tests"}


class ManifestError(Exception):
    pass


class Dep:
    def __init__(self, name, req=None, path=None):
        self.name, self.req, self.path = name, req, path

    def __repr__(self):
        return f"Dep({self.name!r}, {self.req!r}, {self.path!r})"


class Manifest:
    def __init__(self, root, data):
        self.root = Path(root)
        self.data = data
        pkg = data.get("package")
        if not isinstance(pkg, dict):
            raise ManifestError(f"{self.root / MANIFEST}: missing [package] table")
        self.name = self._req(pkg, "name")
        self.version = self._req(pkg, "version")
        self.edition = pkg.get("edition", EDITIONS[-1])
        self.target = pkg.get("target")                 # default compilation target (optional)
        self.description = pkg.get("description", "")
        self.license = pkg.get("license", "")
        if not NAME_RE.match(self.name) or self.name in RESERVED_NAMES:
            raise ManifestError(f"invalid package name '{self.name}' (lowercase letters, digits and "
                                f"underscores, starting with a letter; not one of {sorted(RESERVED_NAMES)})")
        try:
            self.ver = Version(self.version)
        except VersionError as e:
            raise ManifestError(str(e))
        if self.edition not in EDITIONS:
            raise ManifestError(f"unknown edition '{self.edition}' (known: {', '.join(EDITIONS)})")
        self.deps = self._deps("dependencies")
        self.dev_deps = self._deps("dev-dependencies")

    def _req(self, table, key):
        if key not in table or not isinstance(table[key], str):
            raise ManifestError(f"{self.root / MANIFEST}: [package] needs a string '{key}'")
        return table[key]

    def _deps(self, section):
        out = {}
        for name, spec in (self.data.get(section) or {}).items():
            if not NAME_RE.match(name):
                raise ManifestError(f"invalid dependency name '{name}'")
            if isinstance(spec, str):
                dep = Dep(name, spec)
            elif isinstance(spec, dict):
                unknown = set(spec) - {"version", "path"}
                if unknown:
                    raise ManifestError(f"dependency '{name}': unknown key(s) {sorted(unknown)}")
                dep = Dep(name, spec.get("version"), spec.get("path"))
            else:
                raise ManifestError(f"dependency '{name}' must be a version string or a table")
            if dep.req is None and dep.path is None:
                raise ManifestError(f"dependency '{name}' needs a version or a path")
            if dep.req is not None:
                try:
                    Req(dep.req)
                except (VersionError, AttributeError):
                    raise ManifestError(f"dependency '{name}': invalid version requirement '{dep.req}'")
            out[name] = dep
        return out

    # ---- targets -------------------------------------------------------
    @property
    def src(self):
        return self.root / "src"

    def bins(self):
        """[(name, entry file)]: src/main.nix and src/bin/*.nix."""
        out = []
        if (self.src / "main.nix").is_file():
            out.append((self.name, self.src / "main.nix"))
        bindir = self.src / "bin"
        if bindir.is_dir():
            out += [(p.stem, p) for p in sorted(bindir.glob("*.nix"))]
        return out

    def is_lib(self):
        return (self.src / "lib.nix").is_file()

    def modules(self):
        """Dotted module paths of the library part (everything in src except
        main.nix and bin/)."""
        mods = []
        for p in sorted(self.src.rglob("*.nix")):
            rel = p.relative_to(self.src)
            if rel.parts[0] == "bin" or rel.as_posix() == "main.nix":
                continue
            parts = list(rel.with_suffix("").parts)
            mods.append([self.name] + ([] if parts == ["lib"] else parts))
        return mods


def load(root):
    path = Path(root) / MANIFEST
    if not path.is_file():
        raise ManifestError(f"no {MANIFEST} found in {Path(root).resolve()} "
                            f"(create a project with `nix new NAME`)")
    try:
        return Manifest(root, toml.loads(path.read_text(encoding="utf-8")))
    except toml.TomlError as e:
        raise ManifestError(f"{path}: {e}")


def find_root(start):
    """Walk up from `start` to the directory containing nix.toml."""
    p = Path(start).resolve()
    for d in [p, *p.parents]:
        if (d / MANIFEST).is_file():
            return d
    raise ManifestError(f"no {MANIFEST} found in {p} or any parent directory "
                        f"(create a project with `nix new NAME`)")


def edit_dependency(root, name, spec_text=None, dev=False):
    """Add/replace (spec_text) or remove (None) a dependency line in nix.toml."""
    path = Path(root) / MANIFEST
    lines = path.read_text(encoding="utf-8").split("\n")
    header = "[dev-dependencies]" if dev else "[dependencies]"
    start = next((i for i, l in enumerate(lines) if l.strip() == header), None)
    if start is None:
        if spec_text is None:
            return False
        while lines and lines[-1] == "":
            lines.pop()
        lines += ["", header, f"{name} = {spec_text}", ""]
        path.write_text("\n".join(lines), encoding="utf-8")
        return True
    end = next((i for i in range(start + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
    for i in range(start + 1, end):
        if re.match(rf"^\s*{re.escape(name)}\s*=", lines[i]):
            if spec_text is None:
                del lines[i]
            else:
                lines[i] = f"{name} = {spec_text}"
            path.write_text("\n".join(lines), encoding="utf-8")
            return True
    if spec_text is None:
        return False
    insert = end
    while insert > start + 1 and lines[insert - 1].strip() == "":
        insert -= 1
    lines.insert(insert, f"{name} = {spec_text}")
    path.write_text("\n".join(lines), encoding="utf-8")
    return True
