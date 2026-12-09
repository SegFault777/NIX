# Changelog

## NIX-2612e (December 2026)

**Language server, VS Code extension, seven new targets, small language additions.**

* **`nixls`**: language server (LSP 3.17 over stdio, Python only): live syntax and
  type diagnostics with error recovery, completion, go to definition, references,
  rename, hover, inlay hints (inferred types, generic instantiations, slice types),
  signature help, outline, folding and formatting. See
  [docs/user/language-server.md](docs/user/language-server.md).
* **VS Code extension** (`editors/vscode`, `build_vsix.py`): `.vsix` with syntax
  highlighting, snippets and the bundled toolchain.
* **Targets** (`nixc --target`, `nix build --target`, `target =` in `nix.toml`):
  `x86_64-unknown-none` (freestanding ELF, serial console libix),
  `x86_64-pc-windows-msvc` (PE32+ over kernel32), `i386`, `i486`, `i586`, `i686`
  (ELF32; full 64-bit integers) and `aarch64-unknown-linux-gnu`. See
  [docs/user/targets.md](docs/user/targets.md). The new AArch64 and x86-32 code
  generator is simple (stack machine, no register allocation) and about ten times
  slower than x86-64 on a benchmark. The Windows target is verified in a CPU emulator,
  not on a real Windows system.
* **Edition 2612e** ([addendum](docs/user/language-specification-2612e.md)): `%=`,
  local `const`, array `.len`, the generated module `ix.target`, intrinsics `outb`,
  `inb`, `halt` for x86 targets. `usize`/`isize` and pointers follow the target.
* **Compiler**: tokens and AST nodes carry columns (`lexer.Pos`, an `int` subclass,
  so nothing else changed); `Loader.parse`/`read` hooks; `--list-targets`,
  `--image-base`, `--stack-size`.
* **Tests**: 98 checks in `tests/run_tests.sh`, 71 unit tests (editor, formatter,
  package tool, language server) and `tests/test_targets.py` (all targets: test
  cases and the fuzz oracle under qemu-user / Unicorn).
* Known limits: the language server analyses for the default target; code for
  AArch64 and x86-32 is unoptimised; no listing (`-S`) for those targets; division
  by zero is not trapped on AArch64.

## NIX-2612d (December 2026)

**Language edition 2612d, the `nix` project tool and the `nix fmt` formatter.**

* **Edition 2612d** ([addendum](docs/user/language-specification-2612d.md)):
  generic types and procedures (`type Box[T]`, `proc f[T]`, inference and
  explicit `f[i32](...)`), slices `[]T` with bounds-checked indexing and
  `a[x..y]`, `a[x..=y]`, `a[x..]`, `a[..y]`, `for x in` / `for i, x in` over
  arrays and slices, unions, labeled loops (`break name`, `continue name`),
  inclusive ranges `a..=b` and range patterns in `match`, `static var`,
  `alignof(T)`, `use m as alias`. `nixc --edition 2612c|2612d`; new constructs
  are errors under 2612c, and nothing in 2612c changed meaning.
  `union` and `static` (reserved in 2612c) are now keywords; `alignof` is a
  keyword only under 2612d.
* **Bounds traps**: a bad slice index or bound prints
  `index or slice bound out of range` and exits with status 134.
* **`nix` project tool**: `new init build check run test clean fmt add remove
  update tree package publish search info`; manifest `nix.toml`, lock file
  `nix.lock`, semantic-version resolver, path and registry dependencies,
  `.nixpkg` packages with checksums, test runner. See
  [docs/user/nix-tool.md](docs/user/nix-tool.md).
* **`nix fmt`**: token-preserving, idempotent formatter (`--check`, `--diff`);
  `libix`, `examples` and `tests/cases` are formatted with it.
* **nixedit**: `Ctrl-F` / `fmt` formats the buffer; F5/F6 build the whole
  project when the file belongs to one; fixed a lost trailing newline after
  formatting.
* **libix**: `ix.vec` (`Vec[T]`), `ix.slice` (`copy fill reverse sort`),
  `io.print_bytes`, `io.println_bytes`.
* **Tests**: 71 checks in `tests/run_tests.sh` plus 39 unittests (editor,
  formatter, package tool); semantic fuzz test; 14 programs re-run under
  `--edition 2612c`.
* Known limits: at most five promoted variables, generic instances are not
  shared between modules, publishing to remote registries is not implemented.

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
