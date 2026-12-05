-- register allocator stress: deep expressions, many live values, nested calls
use ix.io

proc fib(n: i64) -> i64 is
    if n < 2 then
        return n
    end
    return fib(n - 1) + fib(n - 2)
end

proc id(x: i64) -> i64 is
    return x
end

proc sum8(a: i64, b: i64, c: i64, d: i64, e: i64, f: i64, g: i64, h: i64) -> i64 is
    return a + b + c + d + e + f + g + h
end

proc many_locals() -> i64 is
    -- more live variables than callee-saved registers
    val a: i64 = id(1)
    val b: i64 = id(2)
    val c: i64 = id(3)
    val d: i64 = id(4)
    val e: i64 = id(5)
    val f: i64 = id(6)
    val g: i64 = id(7)
    val h: i64 = id(8)
    var t: i64 = 0
    for i in 0..10 do
        t += a * i + b + c * i + d + e * i + f + g * i + h
    end
    return t + a + b + c + d + e + f + g + h
end

proc deep(x: i64) -> i64 is
    -- right-nested expression deeper than the temporary register pool
    return x + (id(x) * (x + (id(x) * (x + (id(x) * (x + (id(x) * (x + (id(x) * (x + (id(x) * (x + (id(x) * (x + id(x)))))))))))))))
end

proc mixed() -> i64 is
    var s8: i8 = 100
    var u8v: u8 = 200
    var s16: i16 = -300
    var u32v: u32 = 4000000000
    s8 += 100
    u8v += 100
    s16 *= 200
    u32v += 500000000
    return cast(i64, s8) * 1000000000000 + cast(i64, u8v) * 1000000000 + cast(i64, s16) + cast(i64, u32v)
end

proc main() -> i32 is
    io.print_i64(fib(20))
    io.putc('\n')
    io.print_i64(sum8(id(1), id(2) * 3, id(3), id(4) + id(5), 5, 6, id(7), 8))
    io.putc('\n')
    io.print_i64(many_locals())
    io.putc('\n')
    io.print_i64(deep(2))
    io.putc('\n')
    io.print_i64(mixed())
    io.putc('\n')
    var arr: [8]i32
    for i in 0..8 do
        arr[i] = cast(i32, i * i - 20)
    end
    var best: i32 = arr[0]
    for i in 1..8 do
        best = if arr[i] > best then arr[i] else best end
    end
    io.print_i64(best)
    io.putc(' ')
    io.print_i64(arr[3] * arr[7] - arr[1] / 3 + arr[5] % 4)
    io.putc('\n')
    return 0
end
