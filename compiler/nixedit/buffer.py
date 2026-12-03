# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Text buffer: lines, cursor, editing primitives and undo.  No terminal
code lives here so the logic can be tested headlessly."""
from pathlib import Path

UNDO_LIMIT = 200
INDENT = "    "
OPENERS = (" is", " then", " do", " else", "else", " struct")


class Buffer:
    def __init__(self, text=""):
        self.lines = text.replace("\r\n", "\n").split("\n") or [""]
        self.row = self.col = 0
        self.dirty = False
        self.undo_stack = []

    # ---- files ---------------------------------------------------------
    @classmethod
    def load(cls, path):
        return cls(Path(path).read_text(encoding="utf-8"))

    def save(self, path):
        Path(path).write_text(self.text, encoding="utf-8", newline="\n")
        self.dirty = False

    @property
    def text(self):
        return "\n".join(self.lines)

    @property
    def line(self):
        return self.lines[self.row]

    # ---- undo ----------------------------------------------------------
    def snapshot(self):
        self.undo_stack.append((list(self.lines), self.row, self.col))
        del self.undo_stack[:-UNDO_LIMIT]
        self.dirty = True

    def undo(self):
        if not self.undo_stack:
            return False
        self.lines, self.row, self.col = self.undo_stack.pop()
        self.dirty = True
        return True

    # ---- editing -------------------------------------------------------
    def insert(self, text):
        self.snapshot()
        for ch in text:
            if ch == "\n":
                self._newline()
            else:
                l = self.line
                self.lines[self.row] = l[:self.col] + ch + l[self.col:]
                self.col += 1
        self._auto_dedent()

    def _newline(self):
        l = self.line
        indent = l[:len(l) - len(l.lstrip(" "))]
        head = l[:self.col]
        if head.rstrip().endswith(OPENERS) or head.strip() == "else":
            indent += INDENT
        self.lines[self.row] = head
        self.lines.insert(self.row + 1, indent + l[self.col:])
        self.row += 1
        self.col = len(indent)

    def newline(self):
        self.snapshot()
        self._newline()

    def _auto_dedent(self):
        """A line that now consists of just `end`/`else`/`elif` moves left."""
        l = self.line
        s = l.strip()
        if s in ("end", "else", "elif") and l.startswith(INDENT) and self.col == len(l):
            self.lines[self.row] = l[len(INDENT):]
            self.col -= len(INDENT)

    def tab(self):
        self.insert(INDENT)

    def backspace(self):
        if self.col == 0 and self.row == 0:
            return
        self.snapshot()
        if self.col > 0:
            l = self.line
            self.lines[self.row] = l[:self.col - 1] + l[self.col:]
            self.col -= 1
        else:
            prev = self.lines[self.row - 1]
            self.col = len(prev)
            self.lines[self.row - 1] = prev + self.line
            del self.lines[self.row]
            self.row -= 1

    def delete(self):
        if self.col >= len(self.line) and self.row == len(self.lines) - 1:
            return
        self.snapshot()
        if self.col < len(self.line):
            l = self.line
            self.lines[self.row] = l[:self.col] + l[self.col + 1:]
        else:
            self.lines[self.row] += self.lines[self.row + 1]
            del self.lines[self.row + 1]

    # ---- movement ------------------------------------------------------
    def left(self):
        if self.col > 0:
            self.col -= 1
        elif self.row > 0:
            self.row -= 1
            self.col = len(self.line)

    def right(self):
        if self.col < len(self.line):
            self.col += 1
        elif self.row < len(self.lines) - 1:
            self.row += 1
            self.col = 0

    def up(self, n=1):
        self.row = max(0, self.row - n)
        self.col = min(self.col, len(self.line))

    def down(self, n=1):
        self.row = min(len(self.lines) - 1, self.row + n)
        self.col = min(self.col, len(self.line))

    def home(self):
        first = len(self.line) - len(self.line.lstrip(" "))
        self.col = first if self.col != first else 0

    def end(self):
        self.col = len(self.line)

    def goto(self, row, col=0):
        self.row = max(0, min(row, len(self.lines) - 1))
        self.col = max(0, min(col, len(self.line)))
