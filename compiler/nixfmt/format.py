# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""The NIX source formatter.

The formatter works on the token stream of each line and never changes the
tokens of a program, only the white space between them (plus the order of
consecutive `use` lines).  It is therefore safe for every edition and keeps
comments.  The style is fixed (like gofmt):

* 4 spaces per block level; `elif`, `else`, `when` and `end` line up with the
  construct that opened the block; `when` lines are indented inside `match`;
* one space around binary operators, `=`, `->`, keywords; none around `..`,
  `.`, inside brackets, before `,` and `:`, or after the unary operators
  `- @ ^ bnot`;
* comments: end-of-line comments are separated by two spaces;
* at most one blank line in a row, none at the start or end of a block or file,
  one blank line after a top-level `end`;
* consecutive `use` lines are sorted;
* output ends with exactly one newline; line endings are `\\n`.
"""
import re

KEYWORDS = {
    "module", "use", "pub", "proc", "type", "struct", "enum", "union", "const", "var", "val",
    "static", "defer", "loop", "match", "when", "if", "then", "elif", "else", "while", "do",
    "for", "in", "end", "is", "return", "break", "continue", "region", "and", "or", "not",
    "band", "bor", "bxor", "bnot", "shl", "shr", "true", "false", "nil", "cast", "sizeof",
    "alignof",
}
WORD_OPS = {"and", "or", "band", "bor", "bxor", "shl", "shr"}
CALL_KW = {"proc", "cast", "sizeof", "alignof", "enum"}
VALUE_KW = {"true", "false", "nil"}
INDENT = "    "

_TOKEN = re.compile(r'''
      (?P<ws>[ \t\r\f]+)
    | (?P<comment>--.*)
    | (?P<num>0x[0-9a-fA-F_]+|0b[01_]+|\d+\.\d+(?:[eE][+-]?\d+)?|\d[\d_]*)
    | (?P<ident>[A-Za-z_][A-Za-z0-9_]*)
    | (?P<str>"(?:\\.|[^"\\])*")
    | (?P<char>'(?:\\.|[^'\\])')
    | (?P<op>\.\.=|\.\.|->|==|!=|<=|>=|\+=|-=|\*=|/=|%=|[-+*/%<>=(),:.@^\[\]{}])
''', re.X)


class FormatError(Exception):
    def __init__(self, message, line):
        super().__init__(f"line {line}: {message}")
        self.line = line


class Tok:
    __slots__ = ("kind", "text", "role", "sub")

    def __init__(self, kind, text):
        self.kind, self.text = kind, text
        self.role = None
        self.sub = None


def tokenize_line(line, lineno):
    """-> (tokens, comment or None)."""
    toks, pos, comment = [], 0, None
    while pos < len(line):
        m = _TOKEN.match(line, pos)
        if not m:
            raise FormatError(f"unexpected character {line[pos]!r}", lineno)
        kind, text = m.lastgroup, m.group()
        pos = m.end()
        if kind == "ws":
            continue
        if kind == "comment":
            comment = text.rstrip()
            break
        if kind == "ident":
            kind = "kw" if text in KEYWORDS else "ident"
        toks.append(Tok(kind, text))
    return toks, comment


def value_end(t):
    """Can token t be the end of an operand (so that a following `-`, `[`, `^`
    is binary / an index / a dereference)?"""
    if t is None:
        return False
    if t.role in ("value", "close", "postfix"):
        return True
    return t.kind == "kw" and t.text in VALUE_KW


def assign_roles(toks, brackets, carry_prev):
    """Give every token its syntactic role; `brackets` is the stack of open
    bracket kinds (shared across lines); `carry_prev` the last token of the
    previous line when we are inside brackets."""
    prev = carry_prev
    for t in toks:
        k, x = t.kind, t.text
        if k in ("ident", "num", "str", "char"):
            t.role = "value"
        elif k == "kw":
            t.role = "value" if x in VALUE_KW else "callkw" if x in CALL_KW else \
                "wordop" if x in WORD_OPS else "kw"
        elif x in ("(", "{"):
            t.role = "open"
            brackets.append("(")
        elif x == "[":
            t.role = "open"
            t.sub = "index" if value_end(prev) else "type"
            brackets.append(t.sub)
        elif x in (")", "}"):
            t.role = "close"
            if brackets:
                brackets.pop()
        elif x == "]":
            sub = brackets.pop() if brackets else "index"
            t.role = "typeclose" if sub == "type" else "close"
        elif x == "^":
            t.role = "postfix" if value_end(prev) else "prefix"
        elif x == "@":
            t.role = "prefix"
        elif x == "-":
            t.role = "binop" if value_end(prev) else "prefix"
        elif x == ",":
            t.role = "comma"
        elif x == ":":
            t.role = "colon"
        elif x == ".":
            t.role = "dot"
        elif x in ("..", "..="):
            t.role = "range"
        else:
            t.role = "binop"
        prev = t
    return prev


def space_between(p, c):
    cx = c.text
    if p is None:
        return False
    if c.role in ("comma", "colon", "dot", "range", "postfix") or (c.role == "close" and cx != "}"):
        return False
    if c.role == "typeclose":
        return False
    if p.role in ("dot", "range", "prefix", "typeclose"):
        return False
    if p.text in ("(", "[") and p.role == "open":
        return False
    if p.text == "{":
        return cx != "}"
    if cx == "}":
        return True
    if cx == "(":
        return not (value_end(p) or p.text in CALL_KW or p.role == "callkw")
    if cx == "[":
        return c.sub != "index" and not (p.text in ("(",) or p.role == "prefix")
    return True


def join_tokens(toks):
    out, prev = [], None
    for t in toks:
        if space_between(prev, t):
            out.append(" ")
        out.append(t.text)
        prev = t
    return "".join(out)


def format_source(text):
    """Return the canonical formatting of NIX source `text`."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    stack = []          # block kinds: is then else do match struct loop
    brackets = []
    carry = None
    pending_match = False
    out = []            # (kind, text) kind: code / comment / blank
    top_end = False     # previous code line was a top-level `end`
    for lineno, raw in enumerate(lines, 1):
        toks, comment = tokenize_line(raw.expandtabs(4), lineno)
        if not toks and comment is None:
            out.append(("blank", ""))
            continue
        bracket_start = len(brackets)
        if not toks:                                   # comment-only line
            ind = INDENT * (len(stack) + bracket_start)
            out.append(("comment", ind + comment))
            continue
        carry = assign_roles(toks, brackets, carry if bracket_start else None)
        first = toks[0]
        # block structure ------------------------------------------------
        depth_line = None
        for i, t in enumerate(toks):
            x = t.text
            if t.kind != "kw":
                continue
            if x == "end":
                top = stack.pop() if stack else None
                if top in ("then", "else") and stack and stack[-1] == "match":
                    stack.pop()
            elif x in ("elif", "when"):
                if stack and stack[-1] == "then":
                    stack.pop()
            elif x == "else":
                if stack and stack[-1] == "then":
                    stack.pop()
                stack.append("else")
            elif x == "match":
                pending_match = True
            elif x == "do":
                stack.append("match" if pending_match else "do")
                pending_match = False
            elif x in ("is", "then", "struct", "union", "enum", "loop"):
                stack.append(x if x in ("is", "then") else "do")
            if i == 0 and x in ("end", "elif", "when", "else"):
                depth_line = len(stack) - (1 if x == "else" else 0)
        if depth_line is None:
            # depth before this line's own openers: recompute from the first token
            depth_line = None
        out.append(("code", toks, comment, bracket_start, first, depth_line, len(stack)))
    return _render(out, text)


def _render(entries, original):
    """Second pass: needs the stack depth at the *start* of each line, so it is
    recomputed here from the recorded end-of-line depths."""
    # reconstruct start depths: depth at start = depth at end of previous code line
    result = []
    depth_prev = 0
    top_end_pending = False
    prev_kind = "start"
    prev_opened = False
    for e in entries:
        if e[0] == "blank":
            if prev_kind in ("start", "blank"):
                continue
            result.append(("blank", ""))
            prev_kind = "blank"
            continue
        if e[0] == "comment":
            result.append(("comment", e[1]))
            prev_kind = "comment"
            continue
        _, toks, comment, bracket_start, first, depth_line, depth_end = e
        if depth_line is None:
            depth_line = depth_prev
        ind = depth_line + bracket_start
        if bracket_start and first.role == "close" and first.text != "}":
            ind -= 1
        elif bracket_start and first.text == "}":
            ind -= 1
        code = INDENT * ind + join_tokens(toks)
        if comment:
            code += "  " + comment
        result.append(("code", code, first, depth_line, depth_end, bracket_start))
        depth_prev = depth_end
        prev_kind = "code"
    return _assemble(result)


def _assemble(items):
    lines = []
    for i, it in enumerate(items):
        kind = it[0]
        if kind == "blank":
            # no blank right after an opener line or before `end`; fixed up below
            lines.append(("blank", ""))
        elif kind == "comment":
            lines.append(("comment", it[1]))
        else:
            lines.append(("code", it[1], it[2], it[3], it[4], it[5]))
    # remove blanks after openers / before `end`, drop trailing blanks
    cleaned = []
    for i, ln in enumerate(lines):
        if ln[0] == "blank":
            prev = next((l for l in reversed(cleaned) if l[0] != "blank"), None)
            nxt = next((l for l in lines[i + 1:] if l[0] != "blank"), None)
            if prev is None or nxt is None:
                continue
            if prev[0] == "code" and prev[4] > prev[3] and prev[5] == 0 and _opens(prev):
                continue
            if nxt[0] == "code" and nxt[2].kind == "kw" and nxt[2].text == "end":
                continue
        cleaned.append(ln)
    # one blank line after a top-level `end`
    final = []
    for i, ln in enumerate(cleaned):
        if final and final[-1][0] == "code" and _is_top_end(final[-1]) and ln[0] != "blank":
            final.append(("blank", ""))
        final.append(ln)
    while final and final[-1][0] == "blank":
        final.pop()
    texts = _sort_uses([ln[1] for ln in final])
    return "\n".join(texts) + "\n" if texts else ""


def _opens(ln):
    return ln[4] > ln[3] or (ln[2].text in ("elif", "else", "when") and ln[4] >= ln[3])


def _is_top_end(ln):
    return ln[2].kind == "kw" and ln[2].text == "end" and ln[4] == 0 and ln[5] == 0


def _sort_uses(texts):
    out, i = [], 0
    while i < len(texts):
        if texts[i].startswith("use "):
            j = i
            while j < len(texts) and texts[j].startswith("use "):
                j += 1
            run = sorted(set(texts[i:j]), key=lambda s: s.split("--")[0].split())
            out.extend(run)
            i = j
        else:
            out.append(texts[i])
            i += 1
    return out
