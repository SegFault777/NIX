# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""nixfmt - the canonical NIX source formatter behind `nix fmt`."""
from .format import FormatError, format_source

__all__ = ["FormatError", "format_source"]
