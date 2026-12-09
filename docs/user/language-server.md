# Language server and VS Code extension

`nixls` is the NIX language server (Language Server Protocol 3.17 over stdio).
It uses the real compiler front end, so what the editor shows is exactly what
`nixc` accepts, and it needs only Python 3.

```sh
python3 bin/nixls            # speaks LSP on stdin/stdout
python3 bin/nixls --version
```

## Features

| Feature | Details |
|---------|---------|
| Diagnostics | lexical, syntax and type errors while typing; the parser and the type checker recover, so several errors per file are shown and later procedures are still analysed. Errors in imported project modules are published for those files. |
| Completion | identifiers visible at the cursor (locals respect block scope, parameters, type parameters), module members after `mod.`, struct fields after `value.` (also for `[]T`: `ptr`, `len`), enum members after `Enum.`, module paths after `use`, builtin types, keywords and snippets |
| Go to definition | variables, parameters, procedures, types, fields, enum members, modules; across modules and into libix |
| Find references, highlights | workspace wide for project symbols; scope aware for locals |
| Rename | `prepareRename` and `rename` for variables, parameters, type parameters, procedures, types, constants, fields, enum members; refuses keywords, builtin types, names that clash in the same scope and symbols defined in the standard library |
| Hover | signature or declaration, doc comment (`--` lines directly above), inferred type of locals, struct size and field offsets, enum values, **generic instantiations** (`T = i64`), **slice types** (`[]i32` = pointer + length) |
| Inlay hints | inferred types of `val x = ...` and loop variables, and the type arguments chosen for generic calls: `larger[i64](3, 9)` |
| Signature help | while typing call arguments, active parameter highlighted |
| Outline, workspace symbols, folding | `textDocument/documentSymbol`, `workspace/symbol`, `foldingRange` |
| Formatting | `textDocument/formatting` runs `nix fmt` |

Positions use UTF-16 code units as the protocol requires. A project is recognised
by its `nix.toml`; its `edition` and path dependencies are used for analysis. The
server analyses for the default x86-64 target.

Limits: the checker stops at the first error inside one statement; generic
procedures are checked per instantiation, so the body of a generic procedure that
is never called has no diagnostics or hover information; references are found in
files of the workspace folders and the modules they import.

## VS Code (.vsix)

```sh
python3 editors/vscode/build_vsix.py dist      # needs Node.js + npm
code --install-extension dist/nix-lang-2612.5.0.vsix
```

The package bundles the toolchain (compiler, libix, formatter, server), so the only
requirement on the user's machine is Python 3.9+. It adds syntax highlighting,
snippets, bracket/indent rules, the language server and the commands
*NIX: Build and Run Current File*, *NIX: Restart Language Server*, *NIX: Show Toolchain Version*.

Settings: `nix.pythonPath`, `nix.home` (use another NIX installation),
`nix.inlayHints.enabled`, `nix.trace.server`. The language id is `nixlang`
because `.nix` is also the extension of the Nix package manager; associate the
files explicitly if both extensions are installed:
`"files.associations": { "*.nix": "nixlang" }`.

## Other editors

Any LSP client can run `python3 /path/to/nix/bin/nixls` for files of language `nix`.
Neovim:

```lua
vim.lsp.start({ name = "nixls", cmd = { "python3", "/path/to/nix/bin/nixls" },
                root_dir = vim.fs.root(0, { "nix.toml", ".git" }) })
```

Helix (`languages.toml`):

```toml
[language-server.nixls]
command = "python3"
args = ["/path/to/nix/bin/nixls"]
[[language]]
name = "nix-lang"
scope = "source.nixlang"
file-types = ["nix"]
language-servers = ["nixls"]
comment-token = "--"
indent = { tab-width = 4, unit = "    " }
```
