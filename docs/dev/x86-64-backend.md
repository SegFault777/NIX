# x86-64 backend

`codegen.py` turns the typed AST into an instruction list (`x64.py`), which is
printed as NASM text (`nixc -S`) or encoded by `asm.py` and linked by `elf.py`.
Since NIX-2612c the generator is **register based**; the accumulator/stack
machine of 2612a/2612b is gone.

## Register plan

| Registers | Use |
|-----------|-----|
| `r10 r11 r8 r9 rsi rdi` | *pool*: expression temporaries (caller-saved) |
| `rax rcx rdx` | fixed scratch: results of calls, division, shift counts, struct copies, spills |
| `rbx r12 r13 r14 r15` | *promoted variables*: the hottest scalar locals/parameters (callee-saved) |
| `rbp` | frame pointer |
| `rsp` | stack pointer |

`sema.py` counts uses of every scalar local and parameter, weighting each use by
`8^loop-depth` (capped), skips variables whose address is taken (`@x`), and
assigns the five most valuable to the callee-saved registers. The rest live in
the frame. Aggregates (structs, arrays) always live in the frame.

## Frame layout

```
[rbp+16+8*k]   stack-passed argument k (argument 6+k)
[rbp+8]        return address
[rbp]          saved rbp
[rbp-8 ...]    saved callee-saved registers (only those the procedure uses)
below          locals, temporaries (struct literals, struct results), spilled parameters
```

## Expressions

* `val(e)` returns an **operand**: an immediate, a register (possibly a
  promoted variable - read only), an 8-byte memory operand, or an owned
  temporary. `reg(e)` always returns an owned temporary. A binary operation
  evaluates the left operand with `reg()` and folds the right one straight into
  the instruction: `add r, imm8`, `cmp r, [rbp-24]`, `imul r, rbx`.
* Integer values in registers are always **normalised** to their type
  (sign-extended or zero-extended to 64 bits). After operations on narrower
  types a `movsx/movzx/movsxd/mov r32,r32` re-normalises. Mixed-signedness
  `u32` operands are zero-extended before division and comparison.
* `need(e)` estimates how many pool registers a subtree needs (Sethi-Ullman
  style). When the right operand needs more registers than are free, the left
  value is **spilled** with `push`/`pop` (`operands()`), which guarantees that
  evaluation never runs out of registers.
* Immediate forms: `mov r32, imm32` (zero-extending), `xor r32, r32`,
  `add/sub/and/or/xor/cmp r, imm8`, `imul r, r, imm`, `shl r, imm8`,
  multiplication/division/remainder by powers of two become shifts and masks.
* Addresses use `[base + index*scale + disp]`, `[rip + label + disp]`.
  `a[i]` with scale 1/2/4/8 needs no multiplication; larger element sizes use
  `imul r, r, size` once.
* Pointer `+`/`-` folds the scaling into `lea`/immediates.
* `in-place` updates: `x = x op e` and `x op= e` on a promoted variable emit a
  single instruction on its register.

## Conditions

`branch(e, label, when)` compiles a boolean expression straight to jumps:
comparisons become `cmp`/`test` + `jcc` (swapping operands when the constant is
on the left), `and`/`or`/`not` become jump networks. Loops are **rotated**: the
condition is at the bottom of the loop (`jmp cond; body: ...; cond: cmp; jl body`).

## Calls (NIX ABI)

* Arguments 0-5 in `rdi rsi rdx rcx r8 r9`, further ones in the outgoing stack
  area at `[rsp]...` at the call. Result in `rax`. `rbx rbp r12-r15` are
  preserved by the callee; everything else is clobbered.
* A **struct argument** is copied into a caller temporary and passed as a
  pointer to it; the callee owns that copy. A **struct result** is written
  through a hidden pointer passed as argument 0 (the callee returns it in `rax`
  too).
* Before a call the live pool registers are pushed and restored afterwards.
  Arguments that are constants, promoted variables or static addresses are
  moved into their registers last; other arguments are evaluated left to right,
  the last one directly into its register, earlier ones through `push`/`pop`.
* Indirect calls (`proc` values) evaluate the callee first, keep it on the
  stack, and `call rax`.
* `syscall(n, a1..a6)` uses the same machinery with
  `rax rdi rsi rdx r10 r8 r9`.

## Statements

* **defer / region**: the generator keeps a list of pending cleanups. At block
  end, `break`, `continue` and `return` the relevant cleanups are emitted
  inline, newest first; `return` saves `rax` around them.
* **match** compiles to `cmp r, imm; je` chains.
* **Aggregates** are copied with unrolled 8/4/2/1-byte moves up to 128 bytes
  and `rep movsb`/`rep stosb` beyond.
* A **peephole** pass removes unreachable instructions after `jmp`/`ret` and
  jumps to the next label.

## Data sections

Strings go to `.rodata`; globals with initializers to `.data` (string-pointer
initializers are patched with absolute addresses at link time); other globals
to `.bss`. Only referenced procedures and globals are emitted.

## Encoder (`asm.py`)

Forms: `mov` (reg/imm/mem in all useful combinations, byte/word/dword/qword),
`movzx/movsx/movsxd`, `lea` with SIB, ALU `add or and sub xor cmp` (reg-reg,
reg-imm8/imm32, reg-mem, mem-imm), `imul` (2 and 3 operand), `test`, `neg`,
`not`, `cqo`, `idiv`, `div`, `shl/shr/sar` (by `cl` and by immediate), `push`,
`pop`, `call` (rel32 and register), `jmp`, 10 `jcc`, 10 `setcc`, `ret`,
`syscall`, `rep movsb/stosb`, `ud2`. Branches and rip-relative operands use
32-bit pc-relative fields, so instruction sizes are fixed and one pass
suffices; `elf.link()` patches them (with an addend for trailing immediates).

## ELF layout (`elf.py`)

```
0x400000   ELF header (64 bytes) + 2 program headers (112 bytes)
0x4000b0   .text   machine code        \  one PT_LOAD, R+X
           .rodata strings             /
next page  .data   (file backed)       \  one PT_LOAD, R+W
           .bss    (zero filled)       /
```

## Verification

* `tests/fuzz_expr.py` compiles random integer programs and compares them with
  a Python model of the language rules (it found a real `u32` signedness bug).
* During development 2,000+ random programs were also compared with the
  stack-machine compiler of 2612b, and the instruction stream was cross-checked
  with `objdump -D` and GNU `as`.
* On a benchmark set (recursive `fib(35)`, a prime sieve, Collatz, small matrix
  products) 2612c runs about 2.4x faster than 2612b and produces binaries about
  half the size.

## Targets (2612e)

The same generator produces the Windows (PE32+) and freestanding (ELF, no OS) images;
see [back ends](backends.md). AArch64 and x86-32 use a separate generator.

## 2612d regression check

Compiling the 14 programs of the `edition-2612c/*` loop with `--edition 2612c`
and `--edition 2612d` yields **byte-identical executables** (checked with
`cmp`, December 2026), and a CPU-bound loop plus recursive `fib(35)` runs in the
same time under both. The 2612d additions (slices, generics, unions, labels,
ranges, statics) only add code for programs that use them.
