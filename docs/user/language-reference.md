# Language reference (NIX-2612b)

This document describes the language as implemented by `nixc` NIX-2612b.

## Lexical structure

* Source files are UTF-8, extension `.nix`.
* Comments: `--` to end of line.
* Identifiers: `[A-Za-z_][A-Za-z0-9_]*`.
* Integer literals: decimal, `0x` hex, `0b` binary; `_` may separate digits.
* Float literals: `1.5`, `2.0e-3`.
* String literals: `"..."` with C escapes. Character literals: `'a'`, `'\n'`.
* Keywords:
  `module use proc type struct const var val if then elif else while do
  for in end is return break continue region and or not band bor bxor bnot shl
  shr true false nil cast sizeof`.
* `syscall` is a built-in procedure name, not a keyword.

## Grammar

```
program    = { item }
item       = "module" path
           | "use" path
           | "proc" signature "is" block "end"
           | "type" NAME "=" "struct" { NAME ":" type [","] } "end"
           | "const" NAME ":" type "=" const_expr
           | "var" NAME ":" type                 -- global variable
signature  = NAME "(" [ NAME ":" type { "," NAME ":" type } ] ")" [ "->" type ]
path       = NAME { "." NAME }

type       = "^" type | "[" expr "]" type | path
block      = { statement }

statement  = ("var" | "val") NAME [":" type] ["=" expr]
           | "if" expr "then" block { "elif" expr "then" block } ["else" block] "end"
           | "while" expr "do" block "end"
           | "for" NAME "in" expr ".." expr "do" block "end"
           | "region" NAME "do" block "end"
           | "return" [expr]          -- value must start on the same line
           | "break" | "continue"
           | expr [ ("=" | "+=" | "-=" | "*=" | "/=") expr ]
```

## Expressions

Precedence, lowest to highest:

| Level | Operators | Associativity |
|-------|-----------|---------------|
| 1 | `or` | left |
| 2 | `and` | left |
| 3 | `not` (prefix) | - |
| 4 | `== != < <= > >=` | left |
| 5 | `bor` | left |
| 6 | `bxor` | left |
| 7 | `band` | left |
| 8 | `shl shr` | left |
| 9 | `+ -` | left |
| 10 | `* / %` | left |
| 11 | prefix `-`, `bnot`, `@` | - |
| 12 | postfix call `f(x)`, index `a[i]`, field `s.f`, deref `p^` | left |

Because newlines are not significant, a binary operator, `(` or `[` that starts
a new line outside brackets begins a new statement rather than continuing the
previous expression. Inside `(...)` and `[...]` expressions may span lines.

Primary expressions: literals, identifiers, `true`, `false`, `nil`,
`( expr )`, `cast(type, expr)`, `sizeof(type)`.

## Types

| NIX | Size | Notes |
|-----|------|-------|
| `i8 i16 i32 i64` | 1, 2, 4, 8 | signed |
| `u8 u16 u32 u64` | 1, 2, 4, 8 | unsigned |
| `isize`, `usize` | 8 | aliases of `i64`, `u64` |
| `bool` | 1 | `true` / `false` |
| `void` | 0 | procedures without result; `^void` pointers |
| `^T` | 8 | pointer |
| `[N]T` | N * size | fixed array, declared inline |
| `struct` types | fields in order, aligned | copied by value with `=` |
| module types such as `mem.arena` | | written `module.name` |

## Semantics

* **Initialisation.** `var x: T` without initializer is zero-initialised.
* **Constants.** `val` and top-level `const` cannot be reassigned.
* **Inference.** `var x = e` / `val x = e` take the type of `e`; an untyped
  integer constant infers as `i64`.
* **Arithmetic.** Integers promote like C: operands narrower than 32 bits
  become `i32`; equal widths with mixed signs become unsigned; the wider type
  wins otherwise. Results are wrapped to the result type. Division truncates
  toward zero. Division by zero faults (SIGFPE).
* **Conversions.** Integers convert implicitly to any integer type. Pointers
  convert implicitly to and from `^void`; `nil` converts to any pointer.
  Use `cast(T, e)` for anything else between scalars.
* **Constants.** `const` initialisers are compile-time integer expressions
  (literals, other constants, operators, `cast`, `sizeof`).
* **Calls.** Arguments are evaluated left to right. Structs and arrays cannot
  be passed or returned by value.
* **Loops.** `for i in a..b` evaluates `a` and `b` once, iterates `a <= i < b`,
  and `i` has type `i64`.
* **Regions.** `region r do ... end` declares `r: ^mem.arena`; it is released
  when control leaves the block (end, `return`, `break`, `continue`).
* **Memory safety.** NIX does not check pointer validity, bounds, or integer
  overflow. They behave as in C.
* **Entry point.** See the language tour.

## Known limitations in NIX-2612b

No floating point, struct literals, enums, function pointers, generics,
`defer`, visibility control or inline assembly; Linux x86-64 only. These are
tracked in the [roadmap](../project/roadmap.md).
