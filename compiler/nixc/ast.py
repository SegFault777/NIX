# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""AST node type.

Every node is a `Node` with a `kind` string, a source `line`, and
kind-specific attributes.  Types are plain tuples:

    ("name", ["i32"])            named type (dotted for module types)
    ("ptr", T)                   pointer to T      (written ^T)
    ("arr", length_expr, T)      fixed array       (written [N]T)
"""


class Node:
    def __init__(self, kind, line=0, **fields):
        self.kind = kind
        self.line = line
        self.__dict__.update(fields)

    def __repr__(self):
        items = ", ".join(f"{k}={v!r}" for k, v in self.__dict__.items()
                          if k not in ("kind", "line"))
        return f"{self.kind}({items})"
