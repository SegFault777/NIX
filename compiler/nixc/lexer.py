# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Lexer: turns NIX source text into a flat token list.

Newlines are not significant; blocks are closed by keywords (`end`).
Line comments start with `--`.
"""
import re
from dataclasses import dataclass

from .errors import NixError

KEYWORDS = {
    "module", "use", "proc", "type", "struct", "const", "var", "val",
    "if", "then", "elif", "else", "while", "do", "for", "in", "end", "is",
    "return", "break", "continue", "region",
    "and", "or", "not", "band", "bor", "bxor", "bnot", "shl", "shr",
    "true", "false", "nil", "cast", "sizeof",
}

_TOKEN_RE = re.compile(
    r'''
      (?P<ws>[ \t\r]+)
    | (?P<nl>\n)
    | (?P<comment>--[^\n]*)
    | (?P<float>\d+\.\d+(?:[eE][+-]?\d+)?)
    | (?P<int>0x[0-9a-fA-F_]+|0b[01_]+|\d[\d_]*)
    | (?P<ident>[A-Za-z_][A-Za-z0-9_]*)
    | (?P<str>"(?:\\.|[^"\\\n])*")
    | (?P<char>'(?:\\.|[^'\\\n])')
    | (?P<op>\.\.|->|==|!=|<=|>=|\+=|-=|\*=|/=|[-+*/%<>=(),:.@^\[\]])
    ''',
    re.X,
)


@dataclass
class Token:
    kind: str   # ident, kw, int, float, str, char, op, eof
    text: str
    line: int


def tokenize(src, filename="<input>"):
    tokens, pos, line = [], 0, 1
    while pos < len(src):
        m = _TOKEN_RE.match(src, pos)
        if not m:
            raise NixError(f"unexpected character {src[pos]!r}", line, filename)
        kind, text = m.lastgroup, m.group()
        pos = m.end()
        if kind == "nl":
            line += 1
            continue
        if kind in ("ws", "comment"):
            continue
        if kind == "ident" and text in KEYWORDS:
            kind = "kw"
        tokens.append(Token(kind, text, line))
    tokens.append(Token("eof", "", line))
    return tokens
