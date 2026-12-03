# Compiler internals

## Lexer and parser

`tokenize()` runs one verbose regex over the source. Token kinds: `ident`,
`kw`, `int`, `float`, `str`, `char`, `op`, `eof`; each carries a line number.
`..` is matched before `.`, and float literals need digits on both sides of the
dot, so `1..10` lexes as `1`, `..`, `10`. Float tokens exist only to give a
clear "not supported" error.

The parser builds `Node(kind, line, **fields)` objects. Syntax types are
tuples: `("name", [...])`, `("ptr", T)`, `("arr", expr, T)`; resolved types
are `types.Type` objects stored in `.ty`.

* **Newline rule.** Newlines are discarded by the lexer, so ambiguity is
  resolved by line numbers: outside brackets an infix or postfix operator must
  be on the same line as the previous token, and `return` takes a value only
  when it starts on the same line.
* Expressions use a Pratt parser (`BINOPS`, `UNARY_BP` in `parser.py`).

## Loader

`Loader.load_entry()` parses the entry file, then follows every `use`:
`ix.<a>.<b>` maps to `libix/src/<a>/<b>.nix`; other paths are searched relative
to the importing file, then in `-I` directories. Each module is registered
before its imports are followed, so cyclic imports work. `ix.mem` is always
loaded because `region` needs it. A `Module` records the aliases created by
`use` (`io` and `ix.io` for `use ix.io`).

## Semantic analysis

`Sema.run()` works in phases over all modules:

1. **declare**: create a `Symbol` for every struct, const, global and proc.
2. **layout**: compute struct sizes, alignments and field offsets (detects
   structs that contain themselves; pointers may be recursive).
3. **resolve**: types of consts (folded to integers), globals, parameters and
   results.
4. **check**: for each procedure, walk statements and expressions with a scope
   stack. Annotations produced:
   `e.ty` type of every expression; `e.sym` for identifiers and calls;
   `e.off` field offset; `e.esize` element size for indexing; `e.cty` common
   type of a binary operation; `e.pmode`/`e.psize` for pointer arithmetic;
   `decl.sym.off` frame slot; `proc.frame` total frame size.
5. **entry check**: `main` exists in the entry module with a valid signature.

Typing rules live in `assignable()` (implicit conversions) and `binary()`
(promotion via `types.promote`). Compound assignments are checked by building
a synthetic `bin` node (`s.bin`), which the generator reuses.

## Code generation

See [x86-64 backend](x86-64-backend.md).

## Diagnostics

All stages raise `NixError(message, line, filename)`; the driver prints
`file:line: error: message` and exits with status 1.
