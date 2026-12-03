# Language tour

## Comments and layout

```nix
-- A line comment.
```

Whitespace and newlines are not significant. There are no semicolons and no
braces: blocks are closed with `end`.

## Values and variables

```nix
var counter: i32 = 0     -- mutable, explicit type
val limit = 100          -- constant, type inferred (i64 for plain literals)
var total: i64           -- no initializer: zero-initialised
```

Variables without an initializer are always zero, including arrays and structs.

Types: `i8 i16 i32 i64 u8 u16 u32 u64 isize usize bool void`
(`isize`/`usize` are 64-bit). Floating point is not available yet.
Integer types convert to each other implicitly, truncating or extending like C.

## Procedures

```nix
proc add(a: i32, b: i32) -> i32 is
    return a + b
end

proc log_line(msg: ^u8) is     -- no `->` means no return value
    io.println(msg)
end
```

Procedures can be declared in any order. Parameters and results are scalars
(integers, bools, pointers); pass structs and arrays by pointer.

## Control flow

```nix
if x < 0 then
    ...
elif x == 0 then
    ...
else
    ...
end

while n > 0 do
    n -= 1
end

for i in 0..10 do        -- 0,1,...,9 (end is exclusive); i is i64
    ...
end
```

`break` and `continue` work in `while` and `for`.

## Operators

| Kind | Operators |
|------|-----------|
| Arithmetic | `+ - * / %` |
| Comparison | `== != < <= > >=` |
| Logic | `and or not` |
| Bitwise | `band bor bxor bnot shl shr` |
| Assignment | `= += -= *= /=` |

Bitwise operators are words so that `^` and `@` can belong to pointers.
`>>` on signed types is an arithmetic shift.

## Pointers and memory

```nix
var x: i32 = 5
val p: ^i32 = @x        -- @x: address of x
p^ = p^ + 1             -- p^: the value p points to
```

Pointer arithmetic scales by the pointee size: `p + 1` advances by
`sizeof` the pointee, and `p - q` gives an element count. Pointers are indexed
with `p[i]`. `nil` is the null pointer; `^void` is the untyped pointer and
converts to and from any pointer type. `cast(T, e)` converts between scalar
types and `sizeof(T)` gives a size in bytes.

```nix
use ix.mem

val buf: ^u8 = cast(^u8, mem.alloc(256))
mem.set(buf, 0, 256)
mem.free(buf)
```

### Regions

A `region` owns an arena; everything allocated from it is released when the
block ends, also on `return`, `break` and `continue`:

```nix
region r do
    val p = mem.arena_alloc(r, 128)
    ...
end
```

## Structs

```nix
type Point = struct
    x: i32
    y: i32
end

var p: Point
p.x = 3
val q: ^Point = @p
q^.y = 4          -- access fields through a pointer with q^.field
var copy: Point = p   -- structs can be copied with = and initialisers
```

## Arrays

```nix
var table: [16]i32
table[3] = 9
```

## Strings

String literals have type `^u8`, are NUL-terminated and live in read-only
memory. Use `ix.str` for manipulation. Character literals such as `'a'` are `u8`.

## Constants and globals

```nix
const LIMIT: i32 = 3 * 4 + 1      -- evaluated at compile time
var counter: i64                  -- global, zero-initialised, lives in .bss
```

## Modules

`use ix.io` makes the module available as `io`; the full path `ix.io.println`
also works. Your own modules work the same way: `use lib.geometry` loads
`lib/geometry.nix` relative to the importing file (or from a `-I` directory).
A module's name comes from its path; names inside it are public.

Standard modules: `ix.mem`, `ix.io`, `ix.str`, `ix.math`, `ix.sys`.

## System calls

```nix
syscall(1, 1, msg, 12)      -- write(1, msg, 12)
```

`syscall(number, arg1, ... arg6)` issues a Linux x86-64 system call and
returns an `i64` (negative values are `-errno`). It is what libix is built on.

## The entry point

`proc main() -> i32` or `proc main(argc: i32, argv: ^^u8) -> i32` in the entry
file. A `main` without a return type exits with status 0.
