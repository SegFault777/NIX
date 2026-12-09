# Targets

`nixc --target TRIPLE` (and `nix build --target TRIPLE`) compiles for another
instruction set or operating system. `nixc --list-targets` prints the list.

| Triple | Aliases | Output | Runs on |
|--------|---------|--------|---------|
| `x86_64-unknown-linux-gnu` | `x86_64`, `amd64` | static ELF64 | Linux x86-64 (default) |
| `x86_64-unknown-none` | `none` | ELF64 image, base 0x100000 | bare metal / emulator |
| `x86_64-pc-windows-msvc` | `windows` | PE32+ console `.exe` | Windows x86-64 (see the verification note) |
| `i386-unknown-linux-gnu` | `i386` | static ELF32 | Linux x86, 80386 and newer |
| `i486-unknown-linux-gnu` | `i486` | static ELF32 | 80486 and newer |
| `i586-unknown-linux-gnu` | `i586` | static ELF32 | Pentium and newer |
| `i686-unknown-linux-gnu` | `i686` | static ELF32 | Pentium Pro and newer |
| `aarch64-unknown-linux-gnu` | `aarch64`, `arm64` | static ELF64 | Linux AArch64 |

The `gnu` and `msvc` in the names only select the operating system and file
format: NIX programs are always self-contained (no libc, no C runtime, no linker).
Inside the program `ix.target` ([spec 2612e, E4](language-specification-2612e.md))
tells the architecture, the operating system and the pointer width.

```sh
python3 bin/nixc --target aarch64 hello.nix -o hello-arm   # qemu-aarch64 ./hello-arm
python3 bin/nixc --target windows hello.nix                # hello.exe
python3 bin/nix build --target i686                        # target/i686-unknown-linux-gnu/bin/hello
```

`--run` works when the host can execute the target (natively, with `qemu-user`
for foreign Linux targets, or with `wine` for Windows); otherwise `nixc` says so.
A project can name a default target with `target = "..."` in `[package]` of
`nix.toml`; `nix build --target` overrides it. Outputs of other targets go to
`target/<triple>/bin/`.

## Linux, 32-bit x86 (i386, i486, i586, i686)

* Pointers, `usize`, `isize` and slice words are 32 bits; `i64`/`u64` are complete
  (multiplication, division, shifts and comparisons are synthesized).
* System calls use `int 0x80`. The generated code only uses 80386 instructions, so
  every program runs on all processors of the family; the four triples currently
  produce identical code and differ only in the declared minimum processor
  (`ix.target.CPU_LEVEL`).
* The Linux i386 kernel interface differs in the ways libix needs: `mmap2`
  (nr 192), 64-bit `clock_gettime64` (nr 403). Results are sign extended only
  when they are error numbers, so mapped addresses above 2 GiB stay positive.

## Linux, AArch64

Raw `svc #0` system calls with the generic Linux numbers (`write` = 64,
`mmap` = 222, `exit_group` = 94, ...). The stack stays 16-byte aligned.

## Windows

The program is a PE32+ image for the console subsystem linked against `kernel32.dll`
only (`GetStdHandle`, `WriteFile`, `ReadFile`, `ExitProcess`, `VirtualAlloc`,
`VirtualFree`, `GetTickCount64`). `syscall(...)` goes through a small translation
routine in the image, so unchanged libix (`ix.io`, `ix.mem`, `ix.vec`, ...) works.
`argc` is 1 and `argv[0]` is empty. The image has a fixed load address (no ASLR).

> **Verification status.** The Windows target is tested by running the image in a
> CPU emulator that implements those seven kernel32 functions and checks the
> Windows x64 calling convention (aligned stack, shadow space) on every call; the
> PE structure is validated with `pefile`. It has not been run on a real Windows
> installation in this release.

## Freestanding: `x86_64-unknown-none`

There is no operating system. `_start` sets up a stack (`--stack-size`, default
64 KiB, in bss), calls `main` with `argc = 0` and stops the processor with
`cli; hlt` when it returns (the result stays in `rax`). The image is a plain ELF64
executable loaded at `--image-base` (default `0x100000`); load it with an ELF
capable loader or an emulator, or convert it with `objcopy -O binary`.

`ix.sys` is replaced by a freestanding version, so `ix.io`, `ix.mem`, `ix.vec`,
`ix.str` work: output and input go through the first serial port (COM1, 0x3F8),
memory comes from a static 16 MiB heap that is never returned, `exit` halts and
`time_ns` returns 0. The intrinsics `outb`, `inb` and `halt` give access to other
devices. `syscall` is a compile-time error. A failed slice bound check halts.

```nix
use ix.io

proc main() -> i32 is
    io.println("hello from bare metal")      -- appears on the serial console
    return 0
end
```

## Implementation notes

The x86-64 targets (Linux, Windows, freestanding) share the register-based code
generator. AArch64 and 32-bit x86 use a second, simpler code generator that
turns the typed program into operations of a stack machine and lets a small
per-architecture module encode them (see `docs/dev/backends.md`). It does not
allocate registers, so these programs are much slower than for x86-64: on a loop
plus recursion benchmark the i686 build needed 0.22 s against 0.02 s for x86-64
(about ten times); AArch64 was only measured under qemu-user, which is not
representative. Correctness, not speed, is the aim of this generator in this
release.
