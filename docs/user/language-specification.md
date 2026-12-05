# NIX Language Specification - Edition 2612c

**Status: FROZEN.** This document is the normative definition of the NIX
language, edition **2612c** (December 2026). From this edition on the language
is stable: programs that are valid under edition 2612c keep their meaning under
every later edition. How the freeze works is described in
[spec-freeze policy](../project/spec-freeze.md).

Words in this document are used as follows. **Must** / **is an error** marks a
rule that a conforming compiler enforces with a diagnostic. **Undefined** means
the language places no requirement on the behavior of the program.
**Unspecified** means one of several outcomes happens, without a diagnostic and
without otherwise breaking the program. **Implementation-defined** means the
implementation must document the outcome (see [chapter 10](#10-implementation-defined-behavior)).

## Contents

1. [Source text and lexical structure](#1-source-text-and-lexical-structure)
2. [Modules, names and visibility](#2-modules-names-and-visibility)
3. [Types](#3-types)
4. [Declarations](#4-declarations)
5. [Statements](#5-statements)
6. [Expressions](#6-expressions)
7. [Memory model](#7-memory-model)
8. [Program execution](#8-program-execution)
9. [Undefined and unspecified behavior](#9-undefined-and-unspecified-behavior)
10. [Implementation-defined behavior](#10-implementation-defined-behavior)
11. [Grammar](#11-grammar)

---

## 1. Source text and lexical structure

**1.1 Source files.** A source file is UTF-8 text with the extension `.nix`.
Line breaks are `\n` or `\r\n`.

**1.2 Comments.** `--` starts a comment that extends to the end of the line.

**1.3 Newlines.** Newlines are otherwise insignificant, with two exceptions
that resolve ambiguity:

1. Outside parentheses, brackets and braces, a binary operator, `(`, `[`, `{`,
   `.` or `^` continues the previous expression only if it is on the same line
   as the end of that expression. Otherwise it begins a new statement.
2. `return` takes an operand only if the operand starts on the same line.

**1.4 Identifiers.** `[A-Za-z_][A-Za-z0-9_]*`. Identifiers are case sensitive.

**1.5 Keywords.**

```
module use pub proc type struct enum const var val
if then elif else while loop for in do end is
return break continue match when defer region
and or not band bor bxor bnot shl shr
true false nil cast sizeof
```

**1.6 Reserved words.** The words `asm extern union trait impl generic async
await static volatile atomic` and the type names `f32` and `f64` are reserved
for future editions. Using one as an identifier or type is an error.

**1.7 Integer literals.** Decimal (`123`), hexadecimal (`0x7F`) and binary
(`0b1010`). The digit `_` may appear between digits (`1_000_000`). An integer
literal has the *untyped integer constant* type (3.7); its value is
mathematically exact.

**1.8 Character literals.** `'a'`, `'\n'`. A character literal has type `u8`
and the value of its byte.

**1.9 String literals.** `"..."`. A string literal has type `^u8`, designates
a NUL-terminated array of bytes in read-only storage, and is encoded in UTF-8.
Modifying its storage is undefined. Identical string literals may share storage.

**1.10 Escapes** (in character and string literals): `\n` `\t` `\r` `\0` `\\`
`\"` `\'` and `\xHH` (two hexadecimal digits = one byte). Any other escape is an
error.

**1.11 Floating-point literals** (`1.5`, `2e3`) are lexically recognised and
are an error in this edition.

**1.12 Punctuation.** `( ) [ ] { } , : . .. -> = += -= *= /= @ ^` and the
operators `+ - * / % == != < <= > >=`.

## 2. Modules, names and visibility

**2.1 Modules.** A source file is a module. Its name is given by an optional
first declaration `module a.b.c`; otherwise it is the file name without
extension. A module named by `use` is located by its path: `use a.b` loads
`a/b.nix` relative to the directory of the importing file, then relative to
each directory given to the compiler (`-I`). Modules whose path starts with
`ix` belong to the standard library.

**2.2 Imports.** `use a.b.c` makes the module available under its full path
`a.b.c` and under its last component `c`. The last component of the `use`
paths of one module must be unique. Modules may import each other cyclically.

**2.3 Entry module.** The file given to the compiler is the entry module. It
must declare `proc main` (8.1).

**2.4 Scopes.** Names are resolved in this order: local variables and
parameters (innermost block first), then declarations of the current module,
then qualified names `alias.name` or `a.b.name`. A local name hides outer
names. Declaring a name twice in the same scope is an error. Top-level
declarations may appear in any order and may refer to each other freely.

**2.5 Visibility.** A top-level `proc`, `type`, `const` or `var` is **private**
to its module unless it is declared `pub`. Using a private name of another
module is an error. Enum members have the visibility of their enum type;
struct fields are always accessible wherever the struct type is.

**2.6 Qualified names.** `m.name` selects a declaration of module `m`;
`m.Color.red` selects an enum member.

## 3. Types

**3.1 Integer types.** `i8 i16 i32 i64` (signed, two's complement) and
`u8 u16 u32 u64` (unsigned) have widths 8, 16, 32 and 64 bits. `isize` and
`usize` are other names for `i64` and `u64`.

**3.2 `bool`.** Values `true` and `false`, stored in one byte as 1 and 0.

**3.3 `void`.** The absence of a value. It is the result type of procedures
that return nothing and the pointee of `^void`. It cannot be the type of a
variable, field, parameter or array element.

**3.4 Pointers.** `^T` is a pointer to `T` and occupies 8 bytes. `nil` is the
null pointer and converts to every pointer and procedure type. `^void` is the
untyped pointer.

**3.5 Arrays.** `[N]T` is `N` consecutive elements of type `T`; `N` is a
constant expression with `N >= 0`. Arrays are not first-class values: they
cannot be passed, returned or assigned (but see 6.13 and 4.5). An array
expression used where a pointer is expected *decays* to a pointer to its first
element.

**3.6 Structs.** `type S = struct a: T1 b: T2 end` (fields may be separated by
commas) declares a struct. Fields are laid out in order; each field is aligned
to its own alignment and the struct size is rounded up to the struct's
alignment (7.1). A struct may not contain itself directly; recursion goes
through pointers. Structs are first-class values: they may be assigned,
passed to and returned from procedures, in which case they are copied.

**3.7 Untyped integer constant.** The type of an integer literal and of
constant expressions made only of literals. It adapts to the other operand of
a binary operation (6.5). When it must become a variable's type it is `i64`.

**3.8 Enums.** `type C = enum(u8) a  b = 5  c end` declares an enumeration
whose underlying integer type is given in parentheses (default `i32`). Members
without `= value` take the previous value plus one; the first member defaults
to 0. Every value must fit the underlying type; member names must be unique.
Enum members are accessed as `C.a`. An enum is a distinct type: it converts
implicitly to integer types and `bool`, but an integer converts to an enum only
by `cast`.

**3.9 Procedure types.** `proc(T1, T2) -> R` (or without `-> R`) is the type of
procedure values. Two procedure types are the same if parameters and result are
the same. A procedure value is 8 bytes; `nil` converts to it.

**3.10 Type aliases.** `type Name = T` gives `T` another name; the types are
interchangeable.

**3.11 Type identity.** Integer types, `bool`, structs and enums are identical
only to themselves. Pointer types are identical if their targets are;
array types if length and element are; procedure types per 3.9.

**3.12 Implicit conversions.** A value of type *S* may be used where type *T*
is required if:

| T | S |
|---|---|
| integer type | any integer type, `bool`, enum, untyped constant (value converted modulo 2^width) |
| `bool` | integer, `bool`, enum (nonzero becomes `true`) |
| enum `E` | `E` only |
| `^T` | `nil`; `^U` if `T` or `U` is `void` or `U` is `T`; `[N]U` if `U` is `T` or either is `void` |
| procedure type `P` | `nil`; a procedure of type `P` |
| struct `S` | `S` |
| `[N]T` | only the array literal that initialises it (6.13) |

Any other use requires an explicit `cast` or is an error.

## 4. Declarations

**4.1 Constants.** `const NAME: T = expr` declares a compile-time constant of
integer, `bool` or enum type. `expr` is a constant expression (6.16).

**4.2 Variables.** Inside a procedure, `var x: T = e` declares a mutable and
`val x: T = e` a read-only local. The type may be omitted when an initializer is
present, in which case it is the type of the initializer (an untyped integer
constant becomes `i64`, `nil` becomes `^void`). A variable declared without an
initializer (`var x: T`) is zero-initialised: all of its bytes are zero. `val`
requires an initializer. A `val` cannot be assigned or have its fields or
elements modified (through the name itself; data reached through a pointer is
not affected). A local variable is visible from its declaration to the end of
its block.

**4.3 Global variables.** `var NAME: T` at top level declares a variable with
static storage, zero-initialised. It may have a constant initializer
(`= expr`) if its type is scalar: integer/bool/enum (constant expression),
pointer or procedure (`nil`), or `^u8`/`^void` (string literal).

**4.4 Procedures.** `proc name(p: T, ...) -> R is ... end`. Parameters are
local variables initialised with the arguments (structs are copied). Without
`-> R` the procedure returns no value. Parameters and results cannot be
arrays or `void`. Recursion is allowed.

**4.5 Initialisers.** Where an initializer is required to convert to the
declared type, the rules of 3.12 apply. An array variable may be initialised by
an array literal of the same type (`var a: [3]i32 = [3]i32 { 1, 2, 3 }`, or
`val a = [3]i32 { ... }`).

## 5. Statements

**5.1 Block.** A sequence of statements, each executed in order. A block opens
a scope.

**5.2 Expression statement.** Evaluates an expression and discards the value.

**5.3 Assignment.** `lhs = rhs` stores `rhs`, converted to the type of `lhs`
(3.12), into the object designated by `lhs`, which must be a variable, a
dereference `p^`, an element `a[i]` or a field `s.f`. The right operand is
evaluated before the operands of `lhs`. `lhs op= rhs` (for `+ - * /`) is
`lhs = lhs op rhs` with `lhs` evaluated once.

**5.4 `if`.** `if c then ... {elif c then ...} [else ...] end`. Conditions are
scalar (integer, `bool`, enum, pointer, procedure value); zero/`nil`/`false` is
false.

**5.5 `while`.** `while c do ... end` repeats while `c` is true; `c` is
re-evaluated before each iteration.

**5.6 `loop`.** `loop ... end` repeats until it is left by `break` or `return`.

**5.7 `for`.** `for i in lo .. hi do ... end` evaluates `lo` and then `hi`
once, converts both to `i64`, and runs the body for `i = lo, lo+1, ... ` while
`i < hi`. `i` is a new read-only `i64` variable scoped to the body. If
`lo >= hi` the body does not run.

**5.8 `break`, `continue`.** Leave the innermost `while`, `loop` or `for`, or
jump to its next iteration. Using them outside a loop is an error.

**5.9 `match`.** `match e do when v1, v2 then ... when v3 then ... [else ...] end`
evaluates `e` (an integer, `bool` or enum) once and executes the block of the
first `when` that lists an equal value, then continues after `end` (there is
no fall-through). If none matches, the `else` block runs if present. Every
`when` value must be a constant expression, no value may appear twice, and for
an enum subject the values must be members of that enum.

**5.10 `return`.** `return e` ends the procedure, converting `e` to the result
type. `return` without a value is for procedures without a result. A procedure
with a result type must return a value on every `return`; control reaching the
end of a procedure with a result type returns zero.

**5.11 `defer`.** `defer stmt` (or `defer do ... end`) registers code that runs
when control leaves the enclosing block - normally, or through `break`,
`continue` or `return`. Deferred code runs in reverse order of registration,
after the `return` value has been computed. A `return`, `break` or `continue`
inside deferred code is an error.

**5.12 `region`.** `region r do ... end` creates an arena (from the standard
module `ix.mem`), binds the variable `r` of type `^mem.arena` to it, executes
the body, and releases the arena when control leaves the block in any way,
like a `defer`. Memory obtained from the arena must not be used afterwards.

## 6. Expressions

**6.1 Precedence** (lowest to highest):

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
| 11 | prefix `-` `bnot` `@` | - |
| 12 | call `f(x)`, index `a[i]`, field `s.f`, dereference `p^` | left |

**6.2 Evaluation order.** Operands of binary operators, arguments of calls and
the callee of an indirect call are evaluated **left to right**. `and` and `or`
evaluate the right operand only if needed. In an assignment the right side is
evaluated first (5.3).

**6.3 Arithmetic conversions.** For `+ - * / % band bor bxor` and comparisons
the operands are converted to a common type: (1) operands of type `bool` count
as `u8` and enums as their underlying type; (2) an untyped constant takes the
type of the other operand; (3) if both operands are untyped constants the
result is untyped; (4) if either operand is narrower than 32 bits, it counts as
`i32`; (5) operands of equal width and different signedness convert to the
unsigned type; (6) otherwise the wider type is the common type. The result has
the common type (comparisons yield `bool`).

**6.4 Integer arithmetic.** All integer operations wrap modulo 2^N for the N-bit
result type (signed overflow is defined: two's complement). Division and `%`
truncate toward zero and `a == (a / b) * b + a % b`. Division or remainder by
zero, and `MIN / -1` for signed types, are undefined.

**6.5 Shifts.** `shl` and `shr` convert only the left operand (to the type of
6.3 rule 4 applied to itself); the result has that type. `shr` is arithmetic
for signed types and logical for unsigned types. The count must be in
`0 .. width-1` of the result type; otherwise the result is unspecified.

**6.6 Unary operators.** `-x` and `bnot x` use the common type of `x`; `not x`
yields `bool` for any scalar `x`.

**6.7 Enum operands.** Enums may only be compared with `== != < <= > >=` against
the same enum type. Any other operation requires `cast` to an integer first.

**6.8 Comparisons.** Pointers and procedure values compare as unsigned
addresses. Pointer comparison is meaningful only within one object.

**6.9 Pointer arithmetic.** For `p: ^T`: `p + n` and `n + p` advance by
`n * sizeof(T)` bytes; `p - n` moves back; `p - q` (same pointer type) is the
number of `T` elements between them, of type `i64`. A `^void` pointer counts
bytes. Arithmetic that leaves the bounds of the object (one past the end is
allowed) is undefined.

**6.10 Address and dereference.** `@x` yields a pointer to the variable,
element or field `x`; `p^` designates the object `p` points to. Dereferencing
`nil` or an invalid pointer is undefined. `@` on anything that is not a
variable, `p^`, element or field is an error. A struct reached through a
pointer needs an explicit dereference: write `p^.field`.

**6.11 Indexing.** `a[i]` designates element `i` of an array or of the memory a
pointer points to; `i` is any integer. Indexing is not bounds checked.

**6.12 Calls.** `f(a, b)` calls procedure `f`; `v(a, b)` calls a procedure
value. The number of arguments must match and each argument converts to the
parameter type. The result has the result type. Struct arguments are copied. A
call of a procedure without result is a statement only.

**6.13 Literals of aggregates.** `S { f: e, ... }` creates a struct value
(`S` may be module-qualified); unmentioned fields are zero and no field may be
repeated. `[N]T { e1, e2, ... }` creates an array value; missing elements are
zero. The array length is not inferred. An array literal may initialise an
array variable or decay to a pointer to temporary storage whose lifetime is the
enclosing statement.

**6.14 Casts.** `cast(T, e)` converts a scalar `e` (integer, `bool`, enum,
pointer, procedure value) to a scalar type `T`: integers convert modulo 2^width
(sign-extending from signed, zero-extending from unsigned sources); a
conversion to `bool` yields `e != 0`; pointer, procedure value and integer
conversions keep the 64-bit address or value.

**6.15 `sizeof`.** `sizeof(T)` is the size of `T` in bytes (7.1), of type `u64`.

**6.16 Constant expressions.** Built from integer, character and boolean
literals, constants, enum members, `sizeof`, `cast` to integer, enum or `bool`
types, and the operators of 6.1 except `@`, `^`, calls and indexing. They are
evaluated at compile time with the semantics of 6.3-6.5; division by zero or an
invalid shift count in a constant expression is an error.

**6.17 `if` expression.** `if c then a {elif c then b} else d end` evaluates
the first true condition and yields the corresponding operand; the other
operands are not evaluated. The operand types must be integer-like (the result
is the common type), or identical pointer/procedure types (with `nil`
allowed), or `bool`. A branch cannot be an array or `void`; a struct branch is
not allowed either.

**6.18 `syscall`.** `syscall(number, a1, ..., a6)` performs an operating system
call with the given scalar arguments and yields its raw result as `i64`
(negative errno values are not translated). It is a built-in procedure and
exists only on targets that define it (10).

## 7. Memory model

**7.1 Size and alignment.**

| Type | Size | Alignment |
|------|------|-----------|
| `i8 u8 bool` | 1 | 1 |
| `i16 u16` | 2 | 2 |
| `i32 u32` | 4 | 4 |
| `i64 u64 isize usize ^T proc(...)` | 8 | 8 |
| enum | size of underlying type | same |
| `[N]T` | `N * sizeof(T)` | alignment of `T` |
| struct | fields in declaration order, each at the next multiple of its alignment; total rounded up to the largest field alignment | largest field alignment (1 for an empty struct) |

Integers are stored little-endian.

**7.2 Lifetime.** Locals and parameters live until their block (procedure)
ends; using their address afterwards is undefined. Globals live for the whole
program. Memory obtained from a library allocator lives until released.

**7.3 Aliasing.** There are no aliasing restrictions: any two pointers may
refer to the same memory.

**7.4 Threads.** The language defines no threads or atomic operations;
behavior with concurrent access is undefined.

## 8. Program execution

**8.1 Entry point.** Execution starts at `main` of the entry module, declared
either `proc main() -> i32` / `proc main()` or
`proc main(argc: i32, argv: ^^u8) -> i32` (`argc` arguments, `argv` an array
of NUL-terminated strings). `main` needs no `pub`. It must not return a struct.

**8.2 Termination.** When `main` returns, the program ends and the process
exit status is the returned value (the low 8 bits on Linux); a `main` without
result exits with status 0.

**8.3 Initialisation.** Global variables are initialised before `main` starts.
There is no user code that runs before `main`.

## 9. Undefined and unspecified behavior

**Undefined:** reading or writing through `nil`, dangling, out-of-bounds or
misaligned-for-the-target pointers; indexing outside an array; use of memory
after it was released or after its arena/region ended; modifying a string
literal; division or remainder by zero and `MIN / -1`; pointer arithmetic
outside an object; calling a procedure value that does not hold a valid
procedure; data races.

**Unspecified:** the result of a shift whose count is outside `0 .. width-1`;
whether identical string literals share storage; the contents of padding bytes
in structs.

An implementation is **not** required to detect undefined behavior.

## 10. Implementation-defined behavior

A conforming implementation documents: its supported targets; whether
`syscall` exists and the meaning of `number` and its arguments; the calling
convention and data layout of `extern`-free code (not observable by programs);
the limits on the number of arguments, locals and expression complexity; and
the module search path. The reference implementation `nixc` targets Linux
x86-64 where `syscall` is the Linux system call instruction.

The standard module `ix.mem` must provide `type arena`,
`proc arena_new(chunk_size: usize) -> ^arena` and `proc arena_free(a: ^arena)`
for `region` (5.12).

## 11. Grammar

Notation: `{x}` zero or more, `[x]` optional, `a | b` alternatives, quoted text
is a token. `NAME` is an identifier.

```
program      = { item }
item         = "module" path
             | "use" path
             | [ "pub" ] ( proc_decl | type_decl | const_decl | var_decl )
path         = NAME { "." NAME }

proc_decl    = "proc" NAME "(" [ param { "," param } ] ")" [ "->" type ] "is" block "end"
param        = NAME ":" type
type_decl    = "type" NAME "=" ( struct | enum | type )
struct       = "struct" { NAME ":" type [ "," ] } "end"
enum         = "enum" [ "(" type ")" ] { NAME [ "=" expr ] [ "," ] } "end"
const_decl   = "const" NAME ":" type "=" expr
var_decl     = "var" NAME ":" type [ "=" expr ]

type         = "^" type | "[" expr "]" type | proc_type | path
proc_type    = "proc" "(" [ type { "," type } ] ")" [ "->" type ]

block        = { statement }
statement    = ( "var" | "val" ) NAME [ ":" type ] [ "=" expr ]
             | "if" expr "then" block { "elif" expr "then" block } [ "else" block ] "end"
             | "while" expr "do" block "end"
             | "loop" block "end"
             | "for" NAME "in" expr ".." expr "do" block "end"
             | "match" expr "do" { "when" expr { "," expr } "then" block } [ "else" block ] "end"
             | "region" NAME "do" block "end"
             | "defer" ( statement | "do" block "end" )
             | "return" [ expr ]
             | "break" | "continue"
             | expr [ ( "=" | "+=" | "-=" | "*=" | "/=" ) expr ]

expr         = binary expression per 6.1 over:
primary      = INT | CHAR | STRING | "true" | "false" | "nil"
             | NAME | "(" expr ")"
             | "cast" "(" type "," expr ")" | "sizeof" "(" type ")"
             | "if" expr "then" expr { "elif" expr "then" expr } "else" expr "end"
             | path "{" [ NAME ":" expr { "," NAME ":" expr } ] "}"        -- struct literal
             | "[" expr "]" type "{" [ expr { "," expr } ] "}"              -- array literal
postfix      = primary { "(" [ expr { "," expr } ] ")" | "[" expr "]" | "." NAME | "^" }
unary        = ( "-" | "not" | "bnot" | "@" ) unary | postfix
```
