-- nixc-args: --edition 2612c
-- Under edition 2612c `alignof` is an ordinary identifier (no keyword clash).
use ix.io

proc main() -> i32 is
    val alignof: i64 = 8
    var as: i64 = 2
    io.print_i64(alignof * as)
    io.putc('\n')
    return 0
end
