# x86-64 backend

## Execution model

Stack machine with RAX as accumulator. Integer values in RAX are always
**normalised** to their type: sign-extended for signed types, zero-extended for
unsigned types and `bool`. After every operation whose result type is narrower
than 64 bits the generator emits `movsx`/`movzx`/`movsxd`/`mov r32,r32`
(`norm()`). Structs and arrays are represented by their address.

* Binary operation: evaluate left, `push rax`, evaluate right, `mov rcx, rax`,
  `pop rax`, combine in RAX.
* `&&` / `||` short-circuit with labels.
* Assignment: compute the target address, push it, compute the value, pop the
  address into RCX, store `[rcx]` with the right width. Struct assignment uses
  `rep movsb`; zeroing uses `rep stosb`.
* Pointer arithmetic scales the integer operand by the element size.

## Calling convention (NIX ABI)

* The caller pushes arguments left to right (8 bytes each), executes `call`,
  then `add rsp, 8*n`.
* The callee does `push rbp; mov rbp, rsp; sub rsp, frame`. Argument *i* of *n*
  is at `[rbp + 16 + 8*(n-1-i)]`; locals are at `[rbp - offset]`.
* The result is returned in RAX. No register is preserved across calls.
* Entry: `_start` loads argc from `[rsp]` and argv as `rsp+8`, calls `main`,
  and passes its result to `exit_group` (231).
* `syscall(nr, a1..a6)`: values are pushed, then popped into
  rax, rdi, rsi, rdx, r10, r8, r9 and `syscall` is executed (Linux ABI).

## Regions

`region r do ... end` calls `ix.mem.arena_new(65536)`, stores the pointer in a
frame slot, and calls `arena_free` when the block ends. The generator keeps a
stack of open regions so that `return`, `break` and `continue` first free every
region they leave.

## Reachability, rodata and bss

`proc_label()` queues a procedure the first time it is referenced; only queued
procedures are generated. String literals are interned in `.rodata` (NUL
terminated). Referenced globals get space in `.bss`, 16-byte aligned.

## Encoder (`asm.py`)

`encode(op, operands)` returns `(bytes, fixup)`. Supported forms:

| Group | Instructions |
|-------|--------------|
| Moves | `mov r,r`, `mov r,imm32/imm64`, `mov r,[m]`, `mov [m],r` (1/2/4/8 bytes), loads with `movzx`/`movsx`/`movsxd`, `lea` |
| ALU | `add or and sub xor cmp` (reg,reg and reg,imm32), `imul r,r`, `test`, `neg`, `not`, `cqo`, `idiv`, `div`, `shl/shr/sar r,cl` |
| Control | `call`, `jmp`, `jcc` (rel32), `setcc al`, `ret`, `push`, `pop`, `syscall`, `rep movsb/stosb`, `ud2` |

Addressing is `[base+disp8/32]` (SIB emitted for rsp/r12 bases) and
`[rip+rel32]`. Every branch and rip-relative field is a 32-bit pc-relative
displacement, so each instruction has a fixed size and a single pass suffices;
`elf.link()` patches the fields once all addresses are known.

## ELF layout (`elf.py`)

```
0x400000   ELF header (64 bytes) + 2 program headers (112 bytes)
0x4000b0   .text   machine code        \  one PT_LOAD, R+X
           .rodata strings             /
next page+ .bss    zero-initialised    PT_LOAD, R+W, filesz = 0
```

There are no section headers and no dynamic linking; the kernel maps the two
segments and jumps to `_start`.

## Verification

The encoder was checked by disassembling generated programs with
`objdump -D -b binary -mi386:x86-64 -M intel` and comparing every instruction
boundary and byte sequence with `--listing` output, and by assembling the `-S`
text with GNU `as` (Intel syntax). The regression suite runs real programs.
