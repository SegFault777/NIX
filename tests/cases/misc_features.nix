-- if-expressions, initialised globals, constants, loop, pub
use ix.io
use ix.math

var counter: i64 = 41
var greeting: ^u8 = "from .data"
var flag: bool = true
var small: u8 = 200
var untouched: i32

const KB: i64 = 1 shl 10
const MASK: u32 = 0xFF00 bor 0x00F0
const NEG: i32 = -(3 * 4)

proc abs_diff(a: i64, b: i64) -> i64 is
    return if a > b then a - b else b - a end
end

proc sign(x: i64) -> i64 is
    return if x < 0 then -1 elif x == 0 then 0 else 1 end
end

proc main() -> i32 is
    counter += 1
    io.print_i64(counter)
    io.putc(' ')
    io.println(greeting)
    io.print_bool(flag)
    io.putc(' ')
    io.print_i64(small)
    io.putc(' ')
    io.print_i64(untouched)
    io.putc('\n')
    io.print_i64(KB)
    io.putc(' ')
    io.print_u64(MASK)
    io.putc(' ')
    io.print_i64(NEG)
    io.putc('\n')
    io.print_i64(abs_diff(3, 10))
    io.putc(' ')
    io.print_i64(abs_diff(10, 3))
    io.putc(' ')
    io.print_i64(sign(-9) + sign(0) * 10 + sign(7) * 100)
    io.putc('\n')
    var n: i64 = 0
    loop
        n += 3
        if n > 10 then
            break
        end
    end
    io.print_i64(n)
    io.putc(' ')
    val big = if n > 5 then 1000000 else 1 end
    io.print_i64(big * 3)
    io.putc(' ')
    io.print_i64(math.max(3, 9))
    io.putc('\n')
    return 0
end
