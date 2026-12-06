# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Package archives and registries.

A registry is a directory (or a web server with the same layout):

    <registry>/<name>/index.json              versions, checksums, dependencies
    <registry>/<name>/<name>-<version>.nixpkg gzip-compressed tar archive

Archives are deterministic (sorted entries, no timestamps or owners), so the
same sources always give the same checksum.
"""
import gzip
import hashlib
import io
import json
import os
import shutil
import tarfile
import urllib.request
from pathlib import Path

from .manifest import MANIFEST


class RegistryError(Exception):
    pass


def default_registry():
    return os.environ.get("NIX_REGISTRY") or str(Path.home() / ".nix" / "registry")


def default_cache():
    return Path(os.environ.get("NIX_CACHE") or Path.home() / ".nix" / "cache")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


# ---- archives ----------------------------------------------------------
def package_files(manifest):
    """Files shipped in the package: manifest, src/**, README*, LICENSE*."""
    root = manifest.root
    files = [root / MANIFEST]
    files += sorted(p for p in (root / "src").rglob("*") if p.is_file())
    for pat in ("README*", "LICENSE*"):
        files += sorted(p for p in root.glob(pat) if p.is_file())
    return files


def make_archive(manifest):
    """-> (bytes, sha256) of the package archive."""
    prefix = f"{manifest.name}-{manifest.version}"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for f in package_files(manifest):
            data = f.read_bytes()
            info = tarfile.TarInfo(f"{prefix}/{f.relative_to(manifest.root).as_posix()}")
            info.size, info.mtime, info.mode = len(data), 0, 0o644
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            tar.addfile(info, io.BytesIO(data))
    raw = buf.getvalue()
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0) as gz:
        gz.write(raw)
    data = out.getvalue()
    return data, sha256(data)


def extract_archive(data, dest):
    """Unpack into dest/<name>-<version>/ (refusing paths that escape)."""
    dest = Path(dest)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for m in tar.getmembers():
            target = (dest / m.name).resolve()
            if not str(target).startswith(str(dest.resolve())) or not (m.isfile() or m.isdir()):
                raise RegistryError(f"unsafe path in archive: {m.name}")
        tar.extractall(dest)


# ---- registry ----------------------------------------------------------
class Registry:
    def __init__(self, location=None):
        self.location = location or default_registry()

    @property
    def remote(self):
        return self.location.startswith(("http://", "https://"))

    def _read(self, rel):
        if self.remote:
            try:
                with urllib.request.urlopen(f"{self.location.rstrip('/')}/{rel}", timeout=30) as r:
                    return r.read()
            except Exception as e:
                raise RegistryError(f"cannot fetch {rel} from {self.location}: {e}")
        loc = self.location[7:] if self.location.startswith("file://") else self.location
        p = Path(loc) / rel
        if not p.is_file():
            raise FileNotFoundError(rel)
        return p.read_bytes()

    def versions(self, name):
        """Index entries [{version, checksum, deps, edition}] (empty if unknown)."""
        try:
            return json.loads(self._read(f"{name}/index.json"))["versions"]
        except FileNotFoundError:
            return []
        except RegistryError:
            if self.remote:
                return []
            raise

    def names(self):
        if self.remote:
            raise RegistryError("cannot list packages of a remote registry")
        loc = Path(self.location[7:] if self.location.startswith("file://") else self.location)
        return sorted(p.name for p in loc.iterdir() if (p / "index.json").is_file()) if loc.is_dir() else []

    def fetch(self, name, version, checksum, cache):
        """Make `name` `version` available in the cache; returns its directory."""
        target = Path(cache) / f"{name}-{version}"
        stamp = target / ".checksum"
        if stamp.is_file() and stamp.read_text().strip() == checksum:
            return target
        try:
            data = self._read(f"{name}/{name}-{version}.nixpkg")
        except FileNotFoundError:
            raise RegistryError(f"{name} {version} is listed in the index but its archive is missing")
        if sha256(data) != checksum:
            raise RegistryError(f"checksum mismatch for {name} {version} (expected {checksum[:12]}..., "
                                f"got {sha256(data)[:12]}...): the archive was modified")
        if target.exists():
            shutil.rmtree(target)
        Path(cache).mkdir(parents=True, exist_ok=True)
        extract_archive(data, cache)
        if not target.is_dir():
            raise RegistryError(f"archive for {name} {version} has an unexpected layout")
        stamp.write_text(checksum)
        return target

    def publish(self, manifest):
        if self.remote:
            raise RegistryError("publishing to a remote registry is not supported; "
                                "copy the archive from `nix package` to the server")
        loc = Path(self.location[7:] if self.location.startswith("file://") else self.location)
        pkgdir = loc / manifest.name
        index = pkgdir / "index.json"
        entries = json.loads(index.read_text())["versions"] if index.is_file() else []
        if any(e["version"] == manifest.version for e in entries):
            raise RegistryError(f"{manifest.name} {manifest.version} is already published; "
                                f"bump the version in {MANIFEST}")
        data, checksum = make_archive(manifest)
        deps = {}
        for d in manifest.deps.values():
            if d.req is None:
                raise RegistryError(f"dependency '{d.name}' has only a path; give it a version too "
                                    f'(`{d.name} = {{ path = "{d.path}", version = "1.0" }}`) before publishing')
            deps[d.name] = d.req
        pkgdir.mkdir(parents=True, exist_ok=True)
        (pkgdir / f"{manifest.name}-{manifest.version}.nixpkg").write_bytes(data)
        entries.append({"version": manifest.version, "checksum": checksum, "deps": deps,
                        "edition": manifest.edition})
        index.write_text(json.dumps({"name": manifest.name, "versions": entries}, indent=2) + "\n")
        return checksum
