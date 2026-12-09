# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Version information.

NIX versions are named NIX-YYMMx where YYMM is the release cycle
(year and month) and x is a letter naming the revision inside the cycle.
"""
NIX_VERSION = "NIX-2612e"

# Language editions understood by this compiler (oldest first).  The edition
# is part of the language contract: a program written for an edition keeps its
# meaning in every later edition.  Specifications: docs/user/.
EDITIONS = ("2612c", "2612d", "2612e")
EDITION = EDITIONS[-1]
