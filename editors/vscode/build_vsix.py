#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Build the VS Code extension (.vsix) with the NIX toolchain bundled.

    python3 editors/vscode/build_vsix.py [OUTPUT_DIR]

Needs Node.js and npm (network access for `npm install`).  The package is
staged in a temporary directory so the source tree stays clean.
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
SERVER_DIRS = ["compiler/nixc", "compiler/nixls", "compiler/nixfmt", "compiler/nixpkg", "libix"]
SERVER_FILES = ["bin/nixc", "bin/nixls", "bin/nix", "LICENSE"]
EXT_FILES = ["package.json", "extension.js", "language-configuration.json", "README.md",
             "CHANGELOG.md", "LICENSE", ".vscodeignore"]
EXT_DIRS = ["syntaxes", "snippets", "media"]


def run(cmd, cwd):
    print("+", " ".join(cmd), file=sys.stderr)
    subprocess.run(cmd, cwd=cwd, check=True)


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "dist").resolve()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        st = Path(tmp) / "ext"
        st.mkdir()
        for f in EXT_FILES:
            shutil.copy2(HERE / f, st / f)
        for d in EXT_DIRS:
            shutil.copytree(HERE / d, st / d)
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
        for d in SERVER_DIRS:
            shutil.copytree(ROOT / d, st / "server" / d, ignore=ignore)
        (st / "server" / "bin").mkdir(parents=True, exist_ok=True)
        for f in SERVER_FILES:
            shutil.copy2(ROOT / f, st / "server" / f)
        run(["npm", "install", "--omit=dev", "--no-audit", "--no-fund", "--loglevel=error"], st)
        run(["npx", "--yes", "@vscode/vsce@3", "package", "--allow-missing-repository",
             "--skip-license", "--no-yarn", "--baseContentUrl", "https://example.invalid/nix", "--baseImagesUrl", "https://example.invalid/nix", "-o", str(out / "nix-lang.vsix")], st)
    version = json.loads((HERE / "package.json").read_text())["version"]
    final = out / f"nix-lang-{version}.vsix"
    (out / "nix-lang.vsix").replace(final)
    print(final)


if __name__ == "__main__":
    main()
