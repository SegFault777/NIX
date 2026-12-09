# NIX Language support for Visual Studio Code

Language support for [NIX](https://example.invalid/nix) (`.nix` files of the NIX programming language,
not the Nix package manager). The extension bundles the NIX-2612e toolchain; the only requirement is
**Python 3.9+** on the PATH.

## Features

| Feature | How |
|---------|-----|
| Live syntax and type errors | as you type, in the editor and the Problems panel |
| Completion | identifiers in scope, struct fields (`p.`), `Enum.` members, `module.` members, `use` paths, snippets |
| Go to definition / peek | `F12`, also across modules |
| Find references, highlight | `Shift+F12` (workspace wide) |
| Rename symbol | `F2` for variables, parameters, procedures, types, fields, enum members (workspace wide) |
| Hover | types, signatures, doc comments (`--` lines above a declaration), struct sizes |
| Inferred types | inlay hints for `val x = ...`, loop variables, generic instantiations such as `larger[i64](...)`, slice types |
| Signature help | while typing call arguments |
| Outline, folding, formatting | the formatter is `nix fmt` |
| Build and run | command **NIX: Build and Run Current File** |

## Settings

* `nix.pythonPath` - Python interpreter (default `python3`, `py -3` on Windows)
* `nix.home` - use a different NIX installation instead of the bundled one
* `nix.inlayHints.enabled` - toggle type hints (also see `editor.inlayHints.enabled`)
* `nix.trace.server` - protocol tracing

## Notes

* The file extension `.nix` is shared with the Nix package manager's language. If both extensions are
  installed, select the language of a file with *Change Language Mode* → **NIX**, or set
  `"files.associations": { "*.nix": "nixlang" }` for a workspace.
* A project is recognised by its `nix.toml`; its `edition` selects the language edition used for diagnostics.
* The server is also usable from other editors: run `python3 server/bin/nixls` (LSP over stdio).

Licensed under GPL-3.0-or-later.
