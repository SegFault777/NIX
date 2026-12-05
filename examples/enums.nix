-- enum, match, type aliases
use ix.io

type Color = enum(u8)
    red
    green = 5
    blue
end

type Level = enum
    low = -1
    mid
    high = 10
end

type Count = i64
type Name = ^u8

proc color_name(c: Color) -> Name is
    match c do
        when Color.red then
            return "red"
        when Color.green then
            return "green"
        else
            return "other"
    end
end

proc classify(n: i32) -> i32 is
    var r: i32 = 0
    match n do
        when 1, 2, 3 then
            r = 10
        when 100 then
            r = 20
        when -5 then
            r = 30
        else
            r = -1
    end
    return r
end

proc main() -> i32 is
    io.println(color_name(Color.red))
    io.println(color_name(Color.green))
    io.println(color_name(Color.blue))
    io.print_i64(cast(i64, Color.blue))
    io.putc(' ')
    io.print_i64(cast(i64, Level.low))
    io.putc(' ')
    io.print_i64(cast(i64, Level.mid))
    io.putc(' ')
    io.print_i64(cast(i64, Level.high))
    io.putc('\n')
    var c: Color = Color.green
    io.print_bool(c == Color.green)
    io.putc(' ')
    io.print_bool(c != Color.green)
    io.putc('\n')
    var total: Count = 0
    for v in 0..110 do
        total += classify(cast(i32, v))
    end
    io.print_i64(total + classify(-5))
    io.putc('\n')
    io.print_u64(sizeof(Color))
    io.putc(' ')
    io.print_u64(sizeof(Level))
    io.putc('\n')
    return 0
end
