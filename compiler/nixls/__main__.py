# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
import sys

from .server import main

if __name__ == "__main__":
    if "--version" in sys.argv:
        from nixc.version import NIX_VERSION
        print(f"nixls ({NIX_VERSION})")
    else:
        main()
