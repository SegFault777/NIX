# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""`nix new` / `nix init`: project templates."""
from pathlib import Path

from nixc.lexer import EDITIONS

from .manifest import NAME_RE, RESERVED_NAMES, ManifestError

MANIFEST_TMPL = '''[package]
name = "{name}"
version = "0.1.0"
edition = "{edition}"
description = ""
license = "GPL-3.0-or-later"

[dependencies]
'''

BIN_MAIN = '''use ix.io

proc main() -> i32 is
    io.println("Hello from {name}!")
    return 0
end
'''

LIB_MAIN = '''-- The public API of the `{name}` library.
-- Other projects use it with `use {name}` (this file) or `use {name}.<module>`.

pub proc answer() -> i32 is
    return 42
end
'''

BIN_TEST = '''-- Tests are programs: they pass when they exit with status 0 and print what
-- tests/<name>.out contains.
use ix.io

proc main() -> i32 is
    io.println("ok")
    return 0
end
'''

LIB_TEST = '''use ix.io
use {name}

proc main() -> i32 is
    io.print_i64({name}.answer())
    io.putc('\\n')
    return 0
end
'''


def create(directory, name, lib=False):
    if not NAME_RE.match(name) or name in RESERVED_NAMES:
        raise ManifestError(f"invalid package name '{name}': use lowercase letters, digits and "
                            f"underscores, starting with a letter (and not {sorted(RESERVED_NAMES)})")
    d = Path(directory)
    if (d / "nix.toml").exists():
        raise ManifestError(f"{d / 'nix.toml'} already exists")
    (d / "src").mkdir(parents=True, exist_ok=True)
    (d / "tests").mkdir(exist_ok=True)
    (d / "nix.toml").write_text(MANIFEST_TMPL.format(name=name, edition=EDITIONS[-1]), encoding="utf-8")
    (d / ".gitignore").write_text("target/\n", encoding="utf-8")
    if lib:
        (d / "src" / "lib.nix").write_text(LIB_MAIN.format(name=name), encoding="utf-8")
        (d / "tests" / "basic.nix").write_text(LIB_TEST.format(name=name), encoding="utf-8")
        (d / "tests" / "basic.out").write_text("42\n", encoding="utf-8")
    else:
        (d / "src" / "main.nix").write_text(BIN_MAIN.format(name=name), encoding="utf-8")
        (d / "tests" / "basic.nix").write_text(BIN_TEST, encoding="utf-8")
        (d / "tests" / "basic.out").write_text("ok\n", encoding="utf-8")
