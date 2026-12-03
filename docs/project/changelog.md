# Changelog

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
