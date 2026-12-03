# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Allow `python -m nixc`."""
import sys
from .driver import main

sys.exit(main())
