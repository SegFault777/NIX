# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Dependency resolution: one version per package, chosen as the highest one
that satisfies every requirement; path dependencies are used as they are."""
from pathlib import Path

from . import manifest as mf
from .manifest import Manifest, ManifestError
from .registry import Registry, RegistryError
from .semver import Req, Version


class ResolveError(Exception):
    pass


class Pkg:
    def __init__(self, name, version, source, root=None, checksum=None, deps=None, edition=None):
        self.name, self.version = name, version
        self.source = source              # "root" | "path" | "registry"
        self.root = root                  # directory with nix.toml (path/registry/root)
        self.checksum = checksum
        self.deps = deps or {}            # name -> requirement text (or None)
        self.edition = edition

    @property
    def src(self):
        return Path(self.root) / "src"

    def __repr__(self):
        return f"{self.name} {self.version} ({self.source})"


def resolve(root: Manifest, registry: Registry, cache, include_dev=False, locked=None,
            update=()):
    """-> {name: Pkg}, with the root package included.  `locked` is a mapping
    name -> version preferred when it still satisfies the requirements;
    names in `update` ignore it."""
    locked = locked or {}
    pkgs = {root.name: Pkg(root.name, root.version, "root", root.root, None,
                           {n: d.req for n, d in {**root.deps, **(root.dev_deps if include_dev else {})}.items()},
                           root.edition)}
    path_pkgs = {}                         # name -> (Manifest, declared by)
    chosen = {}                            # registry name -> (version str, index entry)

    def path_dep(dep, owner_root):
        base = (Path(owner_root) / dep.path).resolve()
        try:
            m = mf.load(base)
        except ManifestError as e:
            raise ResolveError(f"dependency '{dep.name}': {e}")
        if m.name != dep.name:
            raise ResolveError(f"dependency '{dep.name}' at {dep.path} is the package '{m.name}'")
        if dep.req and not Req(dep.req).matches(m.ver):
            raise ResolveError(f"'{dep.name}' at {dep.path} is version {m.version}, which does not "
                               f"satisfy '{dep.req}'")
        return m

    for _ in range(50):
        constraints = {}                   # registry name -> [(req text, requirer)]
        graph = {root.name: Pkg(root.name, root.version, "root", root.root, None, {}, root.edition)}
        stack = [(root.name, root.root,
                  {**root.deps, **(root.dev_deps if include_dev else {})})]
        seen = set()
        while stack:
            owner, owner_root, deps = stack.pop()
            graph[owner].deps = {n: d.req for n, d in deps.items()}
            for name, dep in deps.items():
                if dep.path is not None:                       # local source
                    m = path_dep(dep, owner_root)
                    if name in graph and graph[name].source != "path":
                        raise ResolveError(f"'{name}' is required both by path and from the registry")
                    if name not in graph:
                        graph[name] = Pkg(name, m.version, "path", m.root, None, {}, m.edition)
                        stack.append((name, m.root, m.deps))
                    continue
                constraints.setdefault(name, []).append((dep.req, owner))
                if name in chosen and name not in graph:
                    ver, entry = chosen[name]
                    graph[name] = Pkg(name, ver, "registry", None, entry["checksum"], {},
                                      entry.get("edition"))
                    stack.append((name, None, {n: mf.Dep(n, r) for n, r in entry["deps"].items()}))
        # (re)choose registry versions that satisfy all current requirements
        changed = False
        for name, reqs in constraints.items():
            if name in graph and graph[name].source == "path":
                raise ResolveError(f"'{name}' is required both by path and from the registry")
            versions = registry.versions(name)
            if not versions:
                raise ResolveError(f"package '{name}' was not found in the registry "
                                   f"({registry.location}); required by {', '.join(sorted({r for _, r in reqs}))}")
            ok = [v for v in versions if all(Req(r).matches(Version(v["version"])) for r, _ in reqs)]
            if not ok:
                have = ", ".join(sorted((v["version"] for v in versions), key=Version))
                need = "; ".join(f"{owner} needs {r}" for r, owner in reqs)
                raise ResolveError(f"no version of '{name}' satisfies all requirements ({need}); "
                                   f"available: {have}")
            best = max(ok, key=lambda v: Version(v["version"]))
            if name in locked and name not in update:
                keep = [v for v in ok if v["version"] == locked[name]]
                if keep:
                    best = keep[0]
            if name not in chosen or chosen[name][0] != best["version"]:
                chosen[name] = (best["version"], best)
                changed = True
        for name in list(chosen):
            if name not in constraints:
                del chosen[name]
                changed = True
        if not changed:
            pkgs = graph
            break
    else:
        raise ResolveError("dependency resolution did not converge")

    for name, (ver, entry) in chosen.items():
        if name in pkgs:
            pkgs[name].version = ver
            pkgs[name].checksum = entry["checksum"]
            pkgs[name].edition = entry.get("edition")
            pkgs[name].source = "registry"
    _check_cycles(pkgs, root.name)
    return pkgs


def _check_cycles(pkgs, root):
    state = {}

    def visit(n, trail):
        if state.get(n) == 1:
            raise ResolveError("dependency cycle: " + " -> ".join(trail + [n]))
        if state.get(n) == 2:
            return
        state[n] = 1
        for d in pkgs[n].deps:
            if d in pkgs:
                visit(d, trail + [n])
        state[n] = 2
    visit(root, [])


def materialize(pkgs, registry, cache):
    """Fetch registry packages into the cache and fill in their `root` dirs."""
    for p in pkgs.values():
        if p.source == "registry":
            p.root = registry.fetch(p.name, p.version, p.checksum, cache)
            try:
                m = mf.load(p.root)
            except ManifestError as e:
                raise ResolveError(str(e))
            p.deps = {n: d.req for n, d in m.deps.items()}
            p.edition = m.edition
