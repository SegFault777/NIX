-- inclusive ranges terminate at the maximum value of the type
use ix.io

proc main() -> i32 is
    var n: i64 = 0
    val hi: u64 = 0xFFFFFFFFFFFFFFFF
    for k in hi - 2..=hi do
        n += 1
    end
    io.print_i64(n)
    var m: i64 = 0
    for b in cast(u8, 250)..=cast(u8, 255) do
        m += 1
    end
    io.putc(' ')
    io.print_i64(m)
    io.putc('\n')
    return 0
end
