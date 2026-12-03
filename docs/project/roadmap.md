# Roadmap

Status of NIX-2612b: native x86-64 backend and libix in NIX. Items are in rough
priority order and are not promises.

## Language

* Floating point (`f32`, `f64`) with SSE2 code generation.
* Struct values as parameters and results; struct and array literals.
* Enums, tagged unions, function pointers.
* `defer` statements and labeled `break`.
* Visibility control (`pub`) for modules.
* Generics or compile-time parameters.
* Inline assembly blocks (`asm`), now that the compiler has its own assembler.
* Checked arithmetic modes.

## Compiler

* Register allocation and peephole optimisation (the stack machine is simple
  but slow); smaller immediates (`imm8`, `mov r32,imm32`).
* Self-hosting: rewrite the compiler in NIX.
* More targets: AArch64, Windows PE and macOS Mach-O output (the editor and
  launchers already work there; only the produced executables differ).
* Debug information (DWARF) and symbol tables in the ELF.

## libix

* Thread-safe allocator, size-class bins, returning memory to the OS.
* Buffered I/O, files and directories, formatting.
* Collections (`ix.vec`, `ix.map`), string builder, random.
* Command-line argument and environment helpers.

## Tools

* nixedit: search and replace, multiple buffers, mouse, jump-to-definition.
* Package manager and build tool (`nix build`).
* Language specification document and conformance tests.
