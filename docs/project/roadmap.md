# Roadmap

Status of NIX-2612e: language editions 2612c, 2612d and 2612e frozen, register-based
x86-64 backend, stack-machine back ends for AArch64 and x86-32, Windows and
freestanding targets, libix in NIX, `nix` project tool, `nix fmt`, language server
and VS Code extension. Items are in rough priority order and are not promises.
Language items become new **editions** (see [spec freeze](spec-freeze.md)); all
of them are expressible without changing the meaning of 2612c programs.

## Language (future editions)

* Floating point (`f32`, `f64`, reserved) with SSE2 code generation.
* Tagged unions and exhaustive `match` on them (plain `union` shipped in 2612d).
* Generic constraints / traits (`trait`, `impl`, reserved); shared generic instances.
* Inline assembly (`asm`, reserved) now that the compiler has its own assembler.
* Foreign linkage (`extern`, reserved) for non-NIX libraries.
* Multiple return values.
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
* More collections (`ix.map`; `ix.vec` and `ix.slice` shipped in 2612d), string builder, random.
* Command-line argument and environment helpers.

## Tools

* nixedit: search and replace, multiple buffers, mouse, jump-to-definition.
* Language server: semantic tokens, code actions, call hierarchy; target selection.
* Register allocation and an optimiser for the AArch64 / x86-32 generator; `-S` listings.
* Windows: verification on real systems; more kernel32 services; `.dll` output.
* `nix publish` to remote registries; registry server.
* Done in 2612d: package manager and build tool (`nix`), formatter (`nix fmt`).
