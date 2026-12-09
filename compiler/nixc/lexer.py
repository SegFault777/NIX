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
    "module", "use", "pub", "proc", "type", "struct", "enum", "const", "var", "val",
    "defer", "loop", "match", "when",
    "if", "then", "elif", "else", "while", "do", "for", "in", "end", "is",
    "return", "break", "continue", "region",
    "and", "or", "not", "band", "bor", "bxor", "bnot", "shl", "shr",
    "true", "false", "nil", "cast", "sizeof",
}

# Words reserved for future editions of the language (see the specification).
RESERVED = {"asm", "extern", "union", "trait", "impl", "generic", "async", "await",
            "static", "volatile", "atomic"}
# Keywords introduced by edition 2612d.  Under edition 2612c `alignof` is an
# ordinary identifier and `union`/`static` stay reserved.
KEYWORDS_2612D = {"union", "static", "alignof"}
EDITIONS = ("2612c", "2612d", "2612e")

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
    | (?P<op>\.\.=|\.\.|->|==|!=|<=|>=|\+=|-=|\*=|/=|%=|[-+*/%<>=(),:.@^\[\]{}])
    ''',
    re.X,
)


class Pos(int):
    """A line number that also knows its column (0-based) and end column.

    It is an ``int`` (the 1-based line), so every place that uses ``line`` as
    a number keeps working; language tools read ``.col`` and ``.end``.
    """
    col = 0
    end = 0

    def __new__(cls, line, col=0, end=0):
        o = int.__new__(cls, line)
        o.col, o.end = col, end
        return o

    def __getnewargs__(self):
        return (int(self), self.col, self.end)


@dataclass
class Token:
    kind: str   # ident, kw, int, float, str, char, op, eof
    text: str
    line: int   # a Pos: line number with .col / .end


def tokenize(src, filename="<input>", edition="2612e", comments=None):
    """Tokenize `src`.  If `comments` is a list, comment tokens are appended."""
    tokens, pos, line, bol = [], 0, 1, 0
    while pos < len(src):
        m = _TOKEN_RE.match(src, pos)
        if not m:
            raise NixError(f"unexpected character {src[pos]!r}", Pos(line, pos - bol, pos - bol + 1), filename)
        kind, text = m.lastgroup, m.group()
        start, pos = pos, m.end()
        if kind == "nl":
            line += 1
            bol = pos
            continue
        if kind == "comment" and comments is not None:
            comments.append(Token("comment", text, Pos(line, start - bol, pos - bol)))
        if kind in ("ws", "comment"):
            continue
        at = Pos(line, start - bol, pos - bol)
        new = edition >= "2612d"
        if kind == "ident" and text in RESERVED and not (new and text in KEYWORDS_2612D):
            raise NixError(f"'{text}' is reserved for a future edition of the language", at, filename)
        if kind == "ident" and (text in KEYWORDS or (new and text in KEYWORDS_2612D)):
            kind = "kw"
        tokens.append(Token(kind, text, at))
    tokens.append(Token("eof", "", Pos(line, pos - bol, pos - bol)))
    return tokens
