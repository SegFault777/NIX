# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Semantic versions and version requirements.

Requirements: `1.2.3` or `^1.2.3` (compatible: same leftmost non-zero part),
`~1.2.3` (patch updates), `=1.2.3`, `>=1.2`, `>1`, `<=2`, `<2.0`, `*`, and
comma separated combinations such as `>=1.2, <1.5`.
"""
import re

_V = re.compile(r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?$")


class VersionError(ValueError):
    pass


class Version:
    def __init__(self, text):
        m = _V.match(text.strip())
        if not m:
            raise VersionError(f"invalid version '{text}'")
        self.major, self.minor, self.patch = (int(x or 0) for x in m.group(1, 2, 3))
        self.pre = m.group(4)
        self.parts = sum(1 for g in m.group(1, 2, 3) if g is not None)

    def key(self):
        # a pre-release sorts before the release it precedes
        pre = (0, self.pre or "") if self.pre else (1, "")
        return (self.major, self.minor, self.patch, pre)

    def __lt__(self, o):
        return self.key() < o.key()

    def __le__(self, o):
        return self.key() <= o.key()

    def __eq__(self, o):
        return isinstance(o, Version) and self.key() == o.key()

    def __hash__(self):
        return hash(self.key())

    def __str__(self):
        return f"{self.major}.{self.minor}.{self.patch}" + (f"-{self.pre}" if self.pre else "")

    __repr__ = __str__


def _bump(v, kind):
    if kind == "major":
        return Version(f"{v.major + 1}.0.0")
    if kind == "minor":
        return Version(f"{v.major}.{v.minor + 1}.0")
    return Version(f"{v.major}.{v.minor}.{v.patch + 1}")


class Req:
    """A conjunction of comparators."""

    def __init__(self, text):
        self.text = text.strip() or "*"
        self.cmps = []          # (op, Version)
        for part in self.text.split(","):
            self._add(part.strip())

    def _add(self, p):
        if p in ("*", ""):
            return
        m = re.match(r"^(\^|~|=|>=|<=|>|<)?\s*(.+)$", p)
        op, v = m.group(1) or "^", Version(m.group(2))
        if op == "^":
            if v.major > 0 or v.parts == 1:
                hi = _bump(v, "major")
            elif v.minor > 0 or v.parts == 2:
                hi = _bump(v, "minor")
            else:
                hi = _bump(v, "patch")
            self.cmps += [(">=", v), ("<", hi)]
        elif op == "~":
            hi = _bump(v, "major" if v.parts == 1 else "minor")
            self.cmps += [(">=", v), ("<", hi)]
        elif op == "=" and v.parts < 3:
            hi = _bump(v, "major" if v.parts == 1 else "minor")
            self.cmps += [(">=", v), ("<", hi)]
        else:
            self.cmps.append((op, v))

    def matches(self, version):
        if version.pre and not any(op == "=" and c.pre for op, c in self.cmps) \
                and not any(c.pre for _, c in self.cmps):
            return False
        for op, c in self.cmps:
            ok = {">=": version >= c, "<=": version <= c, ">": c < version,
                  "<": version < c, "=": version == c}[op]
            if not ok:
                return False
        return True

    def __str__(self):
        return self.text
