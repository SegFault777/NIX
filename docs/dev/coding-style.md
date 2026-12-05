# Coding style

* All code comments, identifiers in the compiler and libix, commit messages
  and documentation are in **English**.
* Every source file starts with an SPDX line:
  `SPDX-License-Identifier: GPL-3.0-or-later`.

## Python (compiler)

* PEP 8, 4-space indent, lines up to 100 columns.
* One responsibility per module; stages communicate only through tokens, the
  AST and generated text.
* Raise `NixError` with a line number for anything the user can cause.

## NIX (libix, examples and tests)

* One module per file in `libix/src/`, starting with `module ix.<name>`.
* Document every public procedure with a `--` comment line above it, and mark
  the public API `pub`; helpers stay private.
* Keep libix self-contained: only `ix.sys` may use raw `syscall`s for I/O
  primitives; other modules build on it.

* 4-space indent, `snake_case` procedures and variables, `PascalCase` types.
* Prefer `val` over `var`; give pointers an explicit type.
* Comments start with `--`.
