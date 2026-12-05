# Changelog

## NIX-2612c (December 2026)

**Language edition 2612c is frozen, and the code generator no longer is a stack machine.**

* **Frozen specification**: `docs/user/language-specification.md` (normative,
  with grammar) and `docs/project/spec-freeze.md`. `nixc --edition 2612c`.
  Words reserved for future editions: `asm extern union trait impl generic
  async await static volatile atomic f32 f64`.
* **Register-based backend**: a six-register temporary pool, the five hottest
  locals/parameters promoted to callee-saved registers (`rbx r12-r15`),
  operands folded into instructions (immediates, memory operands), fused
  compare-and-branch, rotated loops, `base+index*scale+disp` addressing,
  shift/mask strength reduction, peephole pass, register-argument calling
  convention (`rdi rsi rdx rcx r8 r9`, rest on the stack). Benchmarks: about
  2.4x faster and half the binary size of 2612b.
* **New language features**: `pub` visibility, `enum`, type aliases, procedure
  types and values, `match`/`when`, `defer`, `loop`, if-expressions, struct
  values as parameters/results, struct and array literals, global variables
  with constant initializers (`.data`), constants with enum members.
* **Semantics fixes**: the loop variable of `for` is read-only; mixed-signedness
  `u32` division and comparison were wrong in 2612a/2612b (found by the new
  semantic fuzz test) and are fixed; `use` paths must have unique last components.
* **Tests**: 38 checks - 14 programs, 22 required diagnostics, a semantic fuzz
  test (`tests/fuzz_expr.py`) and the editor tests.
* Removed: `module`-level implicit visibility (everything must now be `pub`
  to be used from another module).

## NIX-2612b (December 2026)

**Backend rewrite: C is gone, NIX now compiles to x86-64 assembly and machine code.**

* `nixc` emits NASM-syntax x86-64 assembly (`-S`), encodes it to machine code
  with its own assembler, and writes a static Linux ELF executable. No C
  compiler, assembler, linker or libc is involved. Only reachable procedures
  are emitted (a hello-world binary is about 780 bytes).
* `--listing` prints address, machine-code bytes and assembly per instruction.
* New semantic analysis stage: real type checking with NIX-level diagnostics,
  struct layout, constant folding, name resolution.
* **libix is now written in NIX** on top of the new `syscall` intrinsic:
  `ix.sys`, `ix.mem` (allocator, arenas), `ix.str`, `ix.io`, `ix.math`.
* Multi-file programs: `use a.b` loads `a/b.nix`; top-level `var` globals.
* New tool **nixedit**, a built-in terminal editor with build/run keys, error
  jumping, a command line and shell pass-through (bash, zsh, PowerShell, cmd).
  Launchers for PowerShell and cmd added.
* Removed: C backend, `extern proc`, floating-point types (`f32`, `f64`), the C
  version of libix.
* Changed: untyped integer constants infer as `i64`; regions are now released
  by compiler-generated code instead of a C `cleanup` attribute.
* Tests: 8 programs, 9 diagnostic tests and headless editor tests.

## NIX-2612a (December 2026)

First working snapshot (NIX to C to native, libix in C).
