# Architecture

NIX-2612d is a self-contained native compiler written in Python. It produces
static Linux x86-64 executables with no external tools:

```
 prog.nix  (+ imported modules, libix/src/*.nix)
    |  lexer.py / parser.py   text -> AST
    |  loader.py     find and parse every module
    |  sema.py       names, types, layout, constants, visibility,
    |                register promotion and frame plan
    |  codegen.py    typed AST -> x86-64 instruction list
    |        |  x64.py   instruction IR, NASM-syntax printer      (nixc -S)
    |        |  asm.py   instruction IR -> machine-code bytes
    |  elf.py        label resolution, rel32/abs64 patching, ELF64 image
    v
 prog  (ELF executable)
```

## Modules

| Module | Responsibility |
|--------|----------------|
| `nixc/version.py` | Version string and language edition (single source of truth) |
| `nixc/errors.py` | `NixError` with file and line |
| `nixc/lexer.py` | Regex tokenizer; keywords; reserved words; `--` comments |
| `nixc/ast.py` | Generic `Node`; syntax types are tuples |
| `nixc/parser.py` | Recursive descent for items/statements, Pratt parser for expressions |
| `nixc/loader.py` | Module search, parsing, `use` resolution (cycles allowed) |
| `nixc/types.py` | Type classes, sizes, alignment, arithmetic promotion |
| `nixc/sema.py` | Symbols, type checking, struct/enum layout, constants, visibility, frame plan |
| `nixc/x64.py` | Registers, memory operands, instruction IR, assembly text |
| `nixc/asm.py` | x86-64 encoder (REX, ModRM, SIB, immediates, fixups) |
| `nixc/elf.py` | Static ELF64 writer and linker |
| `nixc/codegen.py` | Register-based code generator ([details](x86-64-backend.md)) |
| `nixc/driver.py` | Command line, `--run`, listing, `--edition` |
| `nixedit/*` | The editor ([editor internals](editor-internals.md)) |
| `nixfmt/format.py` | `nix fmt`: token-preserving line formatter ([details](tools-internals.md)) |
| `nixpkg/*` | `nix` project tool: manifest, resolver, lock file, registry, tests ([details](tools-internals.md)) |
| `libix/src/*.nix` | Runtime library written in NIX |

## Design decisions

* **No external toolchain.** The compiler contains its own assembler and
  linker, so installation is "copy the directory".
* **One IR, two outputs.** The same instruction list is printed as NASM text
  and encoded to bytes, so the assembly shown to users is what runs.
* **Typed AST before code.** `sema.py` annotates every node and rejects bad
  programs with NIX-level messages; the generator trusts the annotations. It
  also decides which variables live in registers, because that needs the whole
  procedure body (use counts, address-taken flags).
* **Registers, not a stack.** Expression temporaries live in a register pool,
  hot variables in callee-saved registers, conditions become fused branches.
* **libix in NIX.** The standard library is ordinary NIX code on top of the
  `syscall` intrinsic; the compiler emits only procedures reachable from `main`.
* **Frozen language, free implementation.** The language is specified in
  [the specification](../user/language-specification.md) and frozen; the
  backend may change freely as long as the conformance tests pass.

## Adding a library module

1. Create `libix/src/<name>.nix` starting with `module ix.<name>`; mark the
   public API `pub`.
2. Document it in `docs/user/libix-reference.md`.
3. Add a test in `tests/cases/`.

No compiler change is needed: `use ix.<name>` loads `libix/src/<name>.nix`.
