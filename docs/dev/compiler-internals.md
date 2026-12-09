# Compiler internals

## Lexer and parser

`tokenize()` runs one verbose regex over the source. Token kinds: `ident`,
`kw`, `int`, `float`, `str`, `char`, `op`, `eof`; each carries a line number.
`..` is matched before `.`, and float literals need digits on both sides of the
dot, so `1..10` lexes as `1`, `..`, `10`. Floats exist only to give a clear
"not part of the language yet" error. Reserved words (`asm`, `union`, ...)
raise an error in the lexer.

The parser builds `Node(kind, line, **fields)` objects. Syntax types are
tuples: `("name", [...])`, `("ptr", T)`, `("arr", expr, T)`, `("fn", [T], R)`;
resolved types are `types.Type` objects stored in `.ty`.

* **Newline rule.** Newlines are discarded by the lexer, so ambiguity is
  resolved by line numbers: outside brackets an infix or postfix operator must
  be on the same line as the previous token, and `return` takes a value only
  when it starts on the same line.
* Expressions use a Pratt parser (`BINOPS`, `UNARY_BP`). A path followed by `{`
  is a struct literal; `[N]T {` starts an array literal; `if` in expression
  position is an if-expression.

## Positions, targets (2612e)

`lexer.Pos` is an `int` (the line) with `.col`/`.end`; tokens and AST nodes carry it, so
`NixError` has `col/end_col`. `targets.py` holds the target table; `Loader` passes it
to `Program.target`, `types.configure(ptr_bits)` sets the pointer width before analysis
(`T.USIZE`, `T.PTR_SIZE`), `Sema` uses it to reject `syscall` on freestanding targets,
to declare `outb/inb/halt`, and to lay out stack-passed parameters for the stack-machine
back ends. `Module.edition` makes edition checks possible in the type checker.
See [back ends](backends.md).

## Editions (2612d)

`lexer.EDITIONS = ("2612c", "2612d")` and `EDITION` is the newest. The parser
receives the selected edition and calls `need_edition(what)` for every 2612d
construct, which raises `<what> requires language edition 2612d` under 2612c.
Keywords: `KEYWORDS_2612D` (`union`, `static`, `alignof`) are keywords only
under 2612d; under 2612c `union` and `static` stay reserved words and
`alignof` is an identifier. Every new rule needs a test (spec D10).

## Generics and slices (2612d)

* **Instantiation.** `Sema.instantiate_type` and `instantiate_proc` deep-copy
  the declaration AST with a type map (`self.tmap`) and analyse the copy as an
  ordinary struct or procedure. Procedure instances get a mangled name
  (`Name__<n>`); instances are cached in `Sema.insts` by (declaration, argument
  type names), so one program has one instance per argument list. `unify(pat, aty, tparams, binds,
  weak)` infers type arguments from argument types; untyped integer constants
  bind weakly (default `i64`).
* **Slices.** A slice is a 16-byte struct-like value (`ptr`, `len`). Arrays and
  string literals convert to slices in `coerce`; indexing and slicing emit a
  bounds check that jumps to the `__nix_oob` stub (message, exit 134).
* **Unions** reuse the struct layout code with every field at offset 0
  (`type.union`); a literal initialises at most one field.
* **Loops.** Labels are kept on loop nodes; `break name` / `continue name`
  resolve to the matching loop's labels. Inclusive range loops are tested with
  `jle` (`s.incl` in `codegen.py`); `tests/cases/range_max.nix` pins that they
  terminate at the type maximum. `for x in` over slices and arrays is lowered by
  `CodeGen.foreach`.
* **`static var`** becomes a global named `<proc>__static<n>_<name>`, visible
  only in its scope.

## Loader

`Loader.load_entry()` parses the entry file, then follows every `use`:
`ix.<a>` maps to `libix/src/<a>.nix`; other paths are searched relative to the
importing file, then in `-I` directories. Each module is registered before its
imports are followed, so cyclic imports work. `ix.mem` is always loaded because
`region` needs it. Two `use` paths with the same last component are an error.

## Semantic analysis

`Sema.run()` works in phases over all modules:

1. **declare**: a `Symbol` for every struct, enum, alias, const, global, proc.
2. **define types**: struct layout, enum values, alias targets. Types are
   resolved lazily under pointers so that recursive types like `^Node` work;
   cycles through values are reported.
3. **resolve**: types of consts (folded), globals (with initializers), and
   procedure signatures.
4. **check bodies**: statements and expressions with a scope stack. Per
   expression the analyzer records `ty` (type) and `cv` (compile-time value
   or `None`); per identifier `sym`; plus layout facts (`off`, `esize`, `cty`,
   `pmode/psize` for pointer arithmetic) and hidden temporaries (`tmp`,
   `argtmp`) for struct literals, struct results and struct arguments.
5. **frame plan** (`finalize`): promote the most used scalars to callee-saved
   registers, assign frame offsets to the rest.
6. **entry check**: `main` exists with a valid signature.

Visibility is enforced in `find()`: a name of another module must be `pub`.

Constant folding happens in two places: `const_eval` for declarations and
`_cv` for expressions (so `1 shl 10 + x` folds the constant part and the
generator emits immediates).

## Code generation

See [x86-64 backend](x86-64-backend.md).

## Diagnostics

All stages raise `NixError(message, line, filename)`; the driver prints
`file:line: error: message` and exits with status 1.
