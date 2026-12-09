# Code generator back ends

```
Loader -> Sema -> CodeGen (x86-64: Linux, Windows, none)  -> x64 IR -> asm.py -> elf.py / pe.py
                \-> StackGen + Machine (AArch64, x86-32)  -> machine code -> elfgen.py
```

`driver.compile_program` selects the generator from `target.arch`
(`targets.py`) after calling `types.configure(ptr_bits)`.

## x86-64 (`codegen.py`)

Register based; see [x86-64 backend](x86-64-backend.md). Target dependent parts:

* `generate()`: entry stub per OS. Linux: `argc/argv` from the stack, `exit_group`.
  Windows: `sub rsp, 8`, `argc = 1`, `argv` in `.data`, exit through the shim.
  None: stack in bss, `call main`, `cli; hlt`.
* `emit_syscall()`: the `syscall` instruction, or `call __nix_syscall` (Windows).
* `windows_shim()`: translates the Linux x86-64 calls libix uses to kernel32
  (`write` -> `WriteFile`, `mmap` -> `VirtualAlloc`, ...). It aligns the stack
  itself because NIX code does not promise 16-byte alignment, and preserves every
  register except `rax`, `rcx`, `r11` like the instruction.
* `emit_builtin()`: `outb`, `inb`, `halt` (`HW_REGS` names the registers).
* `pe.py`: PE32+ writer (3 sections, import directory for kernel32, absolute
  addresses resolved at link time, `__imp_<name>` labels for the IAT slots).

## Stack-machine back ends (`stackgen.py`, `machine.py`, `mach_a64.py`, `mach_x86.py`)

`StackGen` walks the typed AST and calls the operations of a `Machine`. Every
scalar is one 64-bit *cell*, always in the canonical extension of its type, exactly
as in the x86-64 registers. Aggregates are handled by address. Operation set:
`push_imm push_local_addr push_label_addr load store binop divop cmp neg not_ lnot
ext dup drop swap pick jmp jz jnz call_label call_indirect push_ret pop_ret
prologue epilogue memcpy memzero syscall hw entry panic_stub`.
`Machine.depth` counts cells; `StackGen.stmt` asserts that each statement leaves
it unchanged, which catches generator bugs immediately.

Conventions (`Target.arg_slot`, `Target.arg_base` are used by `Sema.finalize`):

* arguments are pushed **left to right**, one cell per argument (16-byte slots on
  AArch64, 8-byte on x86-32); the caller pops them; a struct result uses a hidden
  first argument; the result is returned in `x0` / `edx:eax`;
* parameters are addressed in place: argument *i* of *n* is at
  `fp + arg_base + arg_slot * (n - 1 - i)`; locals at negative offsets from `fp`;
* there is no register allocation: `Sema.finalize` promotes variables only for
  x86-64.

`mach_a64.py`: fixed 32-bit encodings; `mov64` fixups patch four `movz/movk`
instructions with absolute addresses (image base fixed), branch fixups are
`b26` (±128 MiB) and `cb19` (±1 MiB for `cbz`).

`mach_x86.py`: a cell is two stack words. `mul` uses three 32-bit multiplies,
shifts use `shld/shrd`, division calls the generated helper `__nix_udivmod64`
(restoring division, 64 iterations) with sign handling around it. Only 80386
instructions are emitted.

`elfgen.py` writes ELF32 and ELF64 images (RX segment for headers, code and
read-only data, RW segment for data and bss). A new architecture needs a `Machine`
subclass, a `Target` entry, a system call table in `targets.py` and a test line in
`tests/test_targets.py`.

## Testing

`tests/run_targets.py TARGET` compiles `tests/cases` for a target and compares the
output (`name.out32` overrides `name.out` where the pointer size matters);
`tests/fuzz_expr.py N SEED TARGET` runs the random integer oracle on a target;
`tests/emu.py` runs PE and freestanding images in Unicorn.
