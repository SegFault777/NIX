# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""A small TOML subset reader (Python 3.8 has no tomllib): tables, arrays of
tables, strings, integers, booleans, arrays and inline tables."""
import re


class TomlError(Exception):
    pass


_KEY = re.compile(r'\s*([A-Za-z0-9_-]+|"(?:[^"\\]|\\.)*")\s*')
_ESC = {"n": "\n", "t": "\t", "\\": "\\", '"': '"', "r": "\r"}


def _string(s, i):
    j, out = i + 1, []
    while j < len(s):
        c = s[j]
        if c == "\\":
            out.append(_ESC.get(s[j + 1], s[j + 1]))
            j += 2
        elif c == '"':
            return "".join(out), j + 1
        else:
            out.append(c)
            j += 1
    raise TomlError("unterminated string")


def _skip(s, i):
    while i < len(s) and s[i] in " \t\r\n":
        i += 1
    return i


def _value(s, i):
    i = _skip(s, i)
    if i >= len(s):
        raise TomlError("missing value")
    c = s[i]
    if c == '"':
        return _string(s, i)
    if c == "[":
        items, i = [], _skip(s, i + 1)
        while s[i] != "]":
            v, i = _value(s, i)
            items.append(v)
            i = _skip(s, i)
            if s[i] == ",":
                i = _skip(s, i + 1)
            elif s[i] != "]":
                raise TomlError("expected ',' or ']' in array")
        return items, i + 1
    if c == "{":
        table, i = {}, _skip(s, i + 1)
        while s[i] != "}":
            m = _KEY.match(s, i)
            if not m:
                raise TomlError("bad key in inline table")
            key = m.group(1).strip('"')
            i = _skip(s, m.end())
            if s[i] != "=":
                raise TomlError("expected '='")
            v, i = _value(s, i + 1)
            table[key] = v
            i = _skip(s, i)
            if s[i] == ",":
                i = _skip(s, i + 1)
            elif s[i] != "}":
                raise TomlError("expected ',' or '}' in inline table")
        return table, i + 1
    m = re.compile(r"true|false|-?\d+").match(s, i)
    if not m:
        raise TomlError(f"cannot parse value near {s[i:i + 12]!r}")
    t = m.group()
    return (t == "true" if t in ("true", "false") else int(t)), m.end()


def _strip_comment(line):
    out, in_str, i = [], False, 0
    while i < len(line):
        c = line[i]
        if in_str:
            out.append(c)
            if c == "\\":
                out.append(line[i + 1])
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
            out.append(c)
        elif c == "#":
            break
        else:
            out.append(c)
        i += 1
    return "".join(out)


def loads(text):
    root, cur = {}, None
    cur = root
    lines = text.split("\n")
    n = 0
    while n < len(lines):
        line = _strip_comment(lines[n]).strip()
        n += 1
        if not line:
            continue
        try:
            if line.startswith("[["):
                path = [k.strip().strip('"') for k in line[2:line.rindex("]]")].split(".")]
                parent = root
                for k in path[:-1]:
                    parent = parent.setdefault(k, {})
                cur = {}
                parent.setdefault(path[-1], []).append(cur)
            elif line.startswith("["):
                path = [k.strip().strip('"') for k in line[1:line.rindex("]")].split(".")]
                cur = root
                for k in path:
                    cur = cur.setdefault(k, {})
            else:
                m = _KEY.match(line)
                if not m or line[m.end():m.end() + 1] != "=":
                    raise TomlError("expected 'key = value'")
                key = m.group(1).strip('"')
                rest = line[m.end() + 1:]
                # arrays may continue over several lines
                while rest.count("[") > rest.count("]") and n < len(lines):
                    rest += " " + _strip_comment(lines[n]).strip()
                    n += 1
                value, end = _value(rest, 0)
                if rest[end:].strip():
                    raise TomlError("unexpected text after value")
                cur[key] = value
        except (TomlError, ValueError, IndexError) as e:
            raise TomlError(f"line {n}: {e}")
    return root


def quote(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
