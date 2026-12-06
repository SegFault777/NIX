# Design philosophy

NIX is a **mid-level** language: high-level syntax and structure, with direct
access to memory. It borrows the *capability* of C and Rust (pointers, manual
memory, systems programming) but not their *style*.

## Principles

1. **Readable as words.** Blocks open with a keyword and close with `end`.
   Operators that are noisy in C (`&&`, `||`, `!`, `&`, `|`, `^`, `<<`) are
   words: `and`, `or`, `not`, `band`, `bor`, `bxor`, `shl`.
2. **Symbols are for memory.** Because bitwise operators are words, the
   symbols `^` and `@` belong to pointers: `^T` is a pointer type, `p^`
   dereferences, `@x` takes an address. Types read left to right:
   `next: ^Node`.
3. **No hidden machinery.** No preprocessor, no header files, no implicit
   allocation, no garbage collector, no runtime beyond libix.
4. **Safe defaults where free.** Variables are zero-initialised; constants
   (`val`) are the preferred form.
5. **Scoped ownership helpers.** `region` blocks and `defer` give automatic
   release of arenas and other resources, without a borrow checker.
6. **Small and modular.** The compiler is a handful of small modules; libix is
   one source file per module.
7. **Own the whole stack.** NIX compiles straight to machine code and talks to
   the kernel through `syscall`; the toolchain needs nothing but Python.

## Non-goals (for now)

* Memory safety guarantees. NIX trusts the programmer, like C.
* A large standard library. libix stays small and orthogonal.

## Stability

The language is small on purpose so that it can be frozen: editions 2612c and 2612d fix
syntax and semantics, and later editions only add. See
[spec freeze](spec-freeze.md).
