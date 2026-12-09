-- 2612e: %=, local const, array .len, ix.target
use ix.io
use ix.target

proc main() -> i32 is
    const N: i32 = 3 + 4
    const M: i64 = 2 * 5
    var a: [6]i32
    var x: i32 = 100
    x %= N
    io.print_i64(x)
    io.putc(' ')
    var big: i64 = 1000000007
    big %= M * 1000
    io.print_i64(big)
    io.putc(' ')
    io.print_u64(a.len)
    io.putc(' ')
    for i in 0..a.len do
        a[i] = cast(i32, i) * N
    end
    io.print_i64(a[5])
    io.putc(' ')
    match x do
        when N - 5 then io.println("two")
        else io.println("other")
    end
    var k: usize = 0
    if target.PTR_BITS == 64 then
        k = 8
    else
        k = 4
    end
    io.print_u64(sizeof(^i32))
    io.putc(' ')
    io.print_u64(k)
    io.putc(10)
    return 0
end
