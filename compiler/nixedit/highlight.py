# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Tiny syntax highlighter for NIX source (ANSI colours)."""
import re

from nixc.lexer import KEYWORDS, KEYWORDS_2612D
from nixc.types import BUILTIN

COLORS = {"kw": "35", "type": "36", "str": "32", "num": "33", "comment": "90", "op": "0"}
_RE = re.compile(r"""(?P<comment>--.*)|(?P<str>"(?:\\.|[^"\\])*"?|'(?:\\.|[^'\\])'?)"""
                 r"""|(?P<num>\b0x[0-9a-fA-F_]+\b|\b\d[\d_]*\b)|(?P<word>[A-Za-z_]\w*)""")


def classify(line):
    """Return a list with one colour class (or None) per character."""
    cls = [None] * len(line)
    for m in _RE.finditer(line):
        kind = m.lastgroup
        if kind == "word":
            w = m.group()
            kind = "kw" if w in KEYWORDS or w in KEYWORDS_2612D else "type" if w in BUILTIN else None
        if kind:
            for i in range(m.start(), m.end()):
                cls[i] = kind
    return cls


def render(line, left, width, color=True):
    """The visible slice [left, left+width) of `line`, with ANSI colours."""
    seg = line[left:left + width]
    if not color:
        return seg
    cls = classify(line)[left:left + width]
    out, cur = [], None
    for ch, c in zip(seg, cls):
        if c != cur:
            out.append("\x1b[0m" + (f"\x1b[{COLORS[c]}m" if c else ""))
            cur = c
        out.append(ch)
    return "".join(out) + "\x1b[0m"
