-- SPDX-License-Identifier: GPL-3.0-or-later
-- Copyright (C) 2026 The NIX Authors
-- Integer semantics, structs, globals, regions and control flow.
use ix.io
use ix.mem
use ix.math

type Pair = struct
    a: i16
    b: u8
    c: i64
end

const LIMIT: i32 = 3 * 4 + 1
var counter: i64

proc show(label: ^u8, v: i64) is
    io.print(label)
    io.print(" = ")
    io.print_i64(v)
    io.putc('\n')
end

proc first_over(limit: i32) -> i32 is
    region r do
        for i in 0..100 do
            val p: ^i32 = cast(^i32, mem.arena_alloc(r, 4))
            p^ = cast(i32, i * i)
            if p^ > limit then
                return cast(i32, i)          -- region freed on return
            end
        end
    end
    return -1
end

proc main() -> i32 is
    show("neg div", -7 / 2)
    show("neg mod", -7 % 2)
    var u: u8 = 250
    u += 10
    show("u8 wrap", u)
    var s: i8 = 127
    s += 1
    show("i8 wrap", s)
    show("shr signed", -16 shr 2)
    val big: u32 = 0xFFFFFFFF
    show("u32 shr", big shr 28)
    show("u32 + 1", cast(i64, big + 1))
    show("shl", 1 shl 40)
    show("const", LIMIT)
    show("sizeof Pair", sizeof(Pair))
    show("gcd", math.gcd(84, 36))
    show("ipow", math.ipow(3, 5))

    var p: Pair
    p.a = -2
    p.b = 200
    p.c = 1000000007
    var q: Pair = p
    q.a += 1
    show("copy a", q.a)
    show("orig a", p.a)
    show("sum", q.a + q.b + q.c)

    var arr: [5]i32
    for i in 0..5 do
        arr[i] = cast(i32, i * 3)
    end
    val pa: ^i32 = @arr[1]
    val pb: ^i32 = @arr[4]
    show("ptr diff", pb - pa)
    show("ptr read", (pa + 2)^)

    var n: i32 = 0
    for i in 0..10 do
        if i % 2 == 0 then
            continue
        end
        if i > 7 then
            break
        end
        n += cast(i32, i)
        counter += 1
    end
    show("loop sum", n)
    show("counter", counter)
    show("first_over", first_over(50))
    show("logic", cast(i64, (1 < 2 and not (3 < 2)) or false))
    return 0
end
