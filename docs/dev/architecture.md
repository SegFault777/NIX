# Architecture

NIX-2612b is a self-contained native compiler written in Python. It produces
static Linux x86-64 executables with no external tools:

```
 prog.nix  (+ imported modules, libix/src/*.nix)
    |  loader.py     find and parse every module
    |  sema.py       resolve names, check types, lay out structs, fold constants
    |  codegen.py    typed AST -> x86-64 instruction list
    |        |  x64.py   instruction IR, NASM-syntax printer      (nixc -S)
    |        |  asm.py   instruction IR -> machine-code bytes
    |  elf.py        label resolution, rel32 patching, ELF64 image
    v
 prog  (ELF executable)
```

## Modules

| Module | Responsibility |
|--------|----------------|
| `nixc/version.py` | Single source of truth for the version string |
| `nixc/errors.py` | `NixError` with file and line |
| `nixc/lexer.py` | Regex tokenizer; keywords; `--` comments |
| `nixc/ast.py` | Generic `Node`; syntax types are tuples |
| `nixc/parser.py` | Recursive descent for items/statements, Pratt parser for expressions |
| `nixc/loader.py` | Module search, parsing, `use` resolution (cycles allowed) |
| `nixc/types.py` | Type classes, sizes, alignment, arithmetic promotion |
| `nixc/sema.py` | Symbols, type checking, struct layout, constants, frame slots |
| `nixc/x64.py` | Registers, memory operands, instruction IR, assembly text |
| `nixc/asm.py` | x86-64 encoder (REX, ModRM, SIB, rel32 fixups) |
| `nixc/elf.py` | Static ELF64 writer and label linker |
| `nixc/codegen.py` | Stack-machine code generator, reachability, rodata and bss |
| `nixc/driver.py` | Command line, `--run`, listing |
| `nixedit/*` | The editor ([editor internals](editor-internals.md)) |
| `libix/src/*.nix` | Runtime library written in NIX |

## Design decisions

* **No external toolchain.** The compiler contains its own assembler and
  linker, so installation is "copy the directory".
* **One IR, two outputs.** The generator builds a list of instruction tuples.
  The same list is printed as NASM text (`-S`) and encoded to bytes, so the
  assembly shown to users is exactly what is executed.
* **Typed AST before code.** `sema.py` annotates every node (`.ty`, `.sym`,
  `.off`, ...) and rejects bad programs with NIX-level messages; the generator
  trusts these annotations.
* **libix in NIX.** The standard library is ordinary NIX code that uses the
  `syscall` intrinsic. The compiler loads it like user modules and emits only
  procedures reachable from `main`.
* **Simple code first.** A stack machine with RAX as accumulator is easy to
  verify; an optimiser and register allocator are roadmap items.

## Adding a library module

1. Create `libix/src/<name>.nix` starting with `module ix.<name>`.
2. Document it in `docs/user/libix-reference.md`.
3. Add a test in `tests/cases/`.

No compiler change is needed: `use ix.<name>` loads `libix/src/<name>.nix`.
