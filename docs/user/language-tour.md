# Language tour

This tour shows the language by example. The precise rules are in the
[language specification](language-specification.md) (edition 2612c, frozen) and
the [2612d addendum](language-specification-2612d.md).

## Comments and layout

```nix
-- A line comment.
```

Whitespace and newlines are not significant. There are no semicolons and no
braces for blocks: blocks are closed with `end`.

## Values and variables

```nix
var counter: i32 = 0     -- mutable, explicit type
val limit = 100          -- read-only, type inferred (i64 for plain literals)
var total: i64           -- no initializer: zero-initialised
```

Types: `i8 i16 i32 i64 u8 u16 u32 u64 isize usize bool void`. Integer
arithmetic wraps around (no undefined signed overflow). Integer types convert
to each other implicitly; use `cast(T, e)` for explicit conversions.

## Procedures

```nix
pub proc add(a: i32, b: i32) -> i32 is
    return a + b
end
```

Procedures may be declared in any order and may be recursive. A declaration is
private to its module unless it is marked `pub`.

## Control flow

```nix
if x < 0 then ... elif x == 0 then ... else ... end

while n > 0 do n -= 1 end

loop                     -- until break / return
    ...
end

for i in 0..10 do        -- 0..9; i is a read-only i64
    ...
end

match code do
    when 1, 2 then ...
    when 100 then ...
    else ...
end
```

`break` and `continue` work in `while`, `loop` and `for`. `match` has no
fall-through; every `when` value is a constant.

### If-expressions

```nix
val bigger = if a > b then a else b end
val sign = if x < 0 then -1 elif x == 0 then 0 else 1 end
```

## Operators

| Kind | Operators |
|------|-----------|
| Arithmetic | `+ - * / %` |
| Comparison | `== != < <= > >=` |
| Logic | `and or not` |
| Bitwise | `band bor bxor bnot shl shr` |
| Assignment | `= += -= *= /=` |

Bitwise operators are words so that `^` and `@` can belong to pointers.

## Pointers and memory

```nix
var x: i32 = 5
val p: ^i32 = @x        -- @x: address of x
p^ = p^ + 1             -- p^: the value p points to
```

Pointer arithmetic scales by the pointee size. `nil` is the null pointer and
`^void` the untyped pointer. Allocation comes from libix:

```nix
use ix.mem
val buf: ^u8 = cast(^u8, mem.alloc(256))
mem.free(buf)
```

## Regions and defer

```nix
region r do                       -- freed when the block ends,
    val p = mem.arena_alloc(r, 128)   -- also on return, break, continue
end

proc copy_file(...) -> i32 is
    val f = open(...)
    defer close(f)                -- runs on every exit, newest first
    ...
end
```

## Structs and enums

```nix
type Point = struct
    x: i32
    y: i32
end

val p = Point { x: 3, y: 4 }          -- struct literal
var q: Point = p                      -- structs are copied
proc length2(a: Point) -> i32 is      -- by-value parameters and results
    return a.x * a.x + a.y * a.y
end

val r: ^Point = @q
r^.y = 9                              -- fields through a pointer: r^.y

type Color = enum(u8)
    red
    green = 5
    blue
end
val c: Color = Color.green            -- members: Color.green
```

## Arrays

```nix
var table: [16]i32
table[3] = 9
val primes = [4]i32 { 2, 3, 5, 7 }    -- array literal
```

## Procedure values

```nix
type BinOp = proc(i64, i64) -> i64
proc add(a: i64, b: i64) -> i64 is return a + b end
val f: BinOp = add
val r = f(1, 2)
```

## Constants and globals

```nix
const KB: i64 = 1 shl 10              -- compile-time constant
var counter: i64 = 41                 -- global with constant initializer
var greeting: ^u8 = "hello"
```

## Strings

String literals have type `^u8`, are NUL-terminated and live in read-only
memory. Character literals such as `'a'` are `u8`. Use `ix.str` for strings.

## Modules and visibility

`use ix.io` makes the module available as `io` (and as `ix.io`). Your own
modules work the same way: `use lib.geometry` loads `lib/geometry.nix` relative
to the importing file (or a `-I` directory). Only `pub` names can be used from
other modules.

## System calls

```nix
syscall(1, 1, msg, 12)      -- write(1, msg, 12) on Linux
```

## The entry point

`proc main() -> i32` or `proc main(argc: i32, argv: ^^u8) -> i32` in the entry
file. A `main` without a return type exits with status 0.

## Edition 2612d features

```nix
use ix.io
use ix.vec
use ix.slice as sl                       -- use ... as

type Word = union                        -- all fields at offset 0
    whole: u32
    bytes: [4]u8
end

proc larger[T](a: T, b: T) -> T is       -- generic procedure
    return if a > b then a else b end
end

proc sum(s: []i32) -> i64 is             -- slice: pointer + length
    var total: i64 = 0
    for i, x in s do                     -- index and element
        total += x
    end
    return total
end

proc counter() -> i64 is
    static var calls: i64                -- keeps its value between calls
    calls += 1
    return calls
end

proc main() -> i32 is
    var a: [5]i32
    for i in 0..=4 do                    -- inclusive range
        a[i] = cast(i32, i)
    end
    io.print_i64(sum(a[1..4]))           -- slicing is bounds-checked
    outer: for i in 1..=9 do             -- labeled loop
        for j in 1..=9 do
            if i * j == 12 then
                break outer
            end
        end
    end
    var v = vec.new[i64]()               -- Vec[T] from ix.vec
    vec.push(@v, larger(3, 9))
    match v.len do
        when 1..=9 then io.println(" small")
        else io.println(" big")
    end
    vec.free(@v)
    return 0
end
```

An out-of-range slice index or bound prints `index or slice bound out of range`
and ends the program with status 134.
