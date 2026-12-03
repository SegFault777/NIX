# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Allow `python -m nixedit`."""
import sys
from .editor import main

sys.exit(main())
