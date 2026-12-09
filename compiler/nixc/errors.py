# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Diagnostics shared by all compiler stages."""


class NixError(Exception):
    """A user-facing compile error carrying a source location."""

    def __init__(self, message, line=0, filename="<input>"):
        super().__init__(message)
        self.message = message
        self.line = line
        self.col = getattr(line, "col", None)       # set when the position is a lexer Pos
        self.end_col = getattr(line, "end", None)
        self.filename = filename

    def __str__(self):
        return f"{self.filename}:{self.line}: error: {self.message}"
