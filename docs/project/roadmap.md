# Roadmap

Status of NIX-2612c: language edition 2612c frozen, register-based x86-64
backend, libix in NIX. Items are in rough priority order and are not promises.
Language items become new **editions** (see [spec freeze](spec-freeze.md)); all
of them are expressible without changing the meaning of 2612c programs.

## Language (future editions)

* Floating point (`f32`, `f64`, reserved) with SSE2 code generation.
* Slices (`[]T`, pointer + length) and `for x in slice`.
* Tagged unions (`union`, reserved) and exhaustive `match` on them.
* Generics / compile-time parameters (`generic`, reserved).
* Inline assembly (`asm`, reserved) now that the compiler has its own assembler.
* Foreign linkage (`extern`, reserved) for non-NIX libraries.
* Labeled `break` and `continue`; multiple return values.
* Checked arithmetic modes.

## Compiler

* Optimiser: common-subexpression and bounds elimination, inlining of small
  procedures, better instruction selection (`lea` for adds, `cmov`).
* Linear-scan allocation of more than five promoted variables and of pool
  registers across calls (callee-saved temporaries).
* Self-hosting: rewrite the compiler in NIX.
* More targets: AArch64; Windows PE and macOS Mach-O output.
* Debug information (DWARF) and symbol tables in the ELF.

## libix

* Thread-safe allocator, size-class bins, returning memory to the OS.
* Buffered I/O, files and directories, formatting.
* Collections (`ix.vec`, `ix.map`), string builder, random.
* Command-line argument and environment helpers.

## Tools

* nixedit: search and replace, multiple buffers, mouse, jump-to-definition.
* Package manager and build tool (`nix build`).
* Formatter (`nix fmt`) and a language server.
