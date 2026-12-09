# Language server internals (`compiler/nixls/`)

| File | Role |
|------|------|
| `rpc.py` | JSON-RPC framing (`Content-Length`) |
| `server.py` | message loop, request dispatch, diagnostics publishing with coalescing of rapid edits |
| `workspace.py` | open documents (incremental edits, UTF-16 columns), workspace file list, analysis cache |
| `analysis.py` | tolerant front end, symbol index |
| `scopes.py` | token based scope analysis |
| `features.py` | the LSP features |

## Positions

The lexer returns every token's line as `lexer.Pos`, an `int` that also carries
`.col` and `.end`. Parser nodes copy it, so **all compiler diagnostics and AST
nodes know their column** and no other code changed. `NixError.col/end_col` use it.

## Tolerant analysis

* `LspLoader.parse` reads open buffers (the overlay) and replaces characters the
  lexer rejects by `_` so lexing can go on.
* `RecoveringParser` records an error and resynchronises: at statement level it
  skips to the next line, at item level to the next column-0 keyword; only the
  first error per top-level item is kept (later ones are mostly cascades). A missing
  `end` before a column-0 `proc`/`type` is reported once and the item is kept.
* `LspSema` runs every phase per symbol inside `try`, and `stmt` per statement. A
  failed `val x = ...` still declares `x` (as `i64`) and errors that mention it are
  dropped.
* Generic instances are real procedures in `Sema.insts`; their copies keep the
  source positions, so hover and hints work in generic bodies that are used.

## The index (`ModuleIndex`)

`occ: token index -> (role, key)` where a key identifies a symbol across files:
`("top", file, name)`, `("field", file, type, field)`, `("enum", ...)`,
`("local"|"param"|"tparam", file, line, col of the declaring token)`,
`("module", file)`. Locals come from `scopes.ScopeInfo` (token based), so they work
without type information; top-level names, aliases and `a.b.c` chains are resolved
from `Module.symbols/aliases`; fields come from member nodes and struct literals
of the type checker. References and rename analyse every workspace file as an entry
point and collect occurrences of the same key.

## Completion after a dot

The text is patched (`x.` -> `x.__nix_c`) and analysed; the type checker types the
base expression before it reports the missing member, so the base type is available
even though the code does not compile.

## Tests

`tests/test_lsp.py` starts the real `bin/nixls` and drives it through
`tests/lsp_client.py`. The packaged server is also checked with an independent
JSON-RPC client (Node `vscode-jsonrpc`) during the VSIX build verification.
