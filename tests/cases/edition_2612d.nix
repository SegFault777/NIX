-- unions, labeled loops, range patterns, inclusive ranges, statics, alignof
use ix.io
use ix.math as m

type Word = union
    whole: u32
    bytes: [4]u8
    half: u16
end

type Packet = struct
    tag: u8
    body: Word
end

proc classify(n: i64) -> i64 is
    match n do
        when 0 then
            return 100
        when 1..=9 then
            return 10
        when 10..=99, 1000 then
            return 20
        else
            return -1
    end
end

proc counter() -> i64 is
    static var calls: i64
    static var base: i64 = 1000
    calls += 1
    return base + calls
end

proc find_pair(target: i64) -> i64 is
    var found: i64 = -1
    outer: for i in 1..=9 do
        for j in 1..=9 do
            if i * j == target then
                found = i * 100 + j
                break outer
            end
            if j > i then
                continue outer
            end
        end
    end
    return found
end

proc main() -> i32 is
    var w: Word
    w.whole = 0x04030201
    io.print_i64(w.bytes[0])
    io.print_i64(w.bytes[3])
    io.putc(' ')
    io.print_u64(w.half)
    io.putc(' ')
    io.print_u64(sizeof(Word))
    io.print_u64(alignof(Word))
    io.print_u64(sizeof(Packet))
    io.print_u64(alignof(Packet))
    io.putc(' ')
    val lit = Word { half: 513 }
    io.print_u64(lit.whole)
    io.putc('\n')

    io.print_i64(classify(0))
    io.putc(' ')
    io.print_i64(classify(5))
    io.putc(' ')
    io.print_i64(classify(50))
    io.putc(' ')
    io.print_i64(classify(1000))
    io.putc(' ')
    io.print_i64(classify(500))
    io.putc('\n')

    counter()
    counter()
    io.print_i64(counter())
    io.putc(' ')
    io.print_i64(find_pair(12))
    io.putc(' ')
    io.print_i64(find_pair(7))
    io.putc(' ')
    var s: i64 = 0
    for i in 0..=4 do
        s += i
    end
    io.print_i64(s)
    io.putc(' ')
    io.print_i64(m.max(4, 11))
    io.putc('\n')
    return 0
end
