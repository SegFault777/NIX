-- procedure values (function pointers)
use ix.io

type BinOp = proc(i64, i64) -> i64

type Ops = struct
    name: ^u8
    fn: BinOp
end

proc add(a: i64, b: i64) -> i64 is
    return a + b
end

proc mul(a: i64, b: i64) -> i64 is
    return a * b
end

proc apply(f: BinOp, a: i64, b: i64) -> i64 is
    return f(a, b)
end

proc twice(f: proc(i64) -> i64, x: i64) -> i64 is
    return f(f(x))
end

proc inc(x: i64) -> i64 is
    return x + 1
end

proc main() -> i32 is
    io.print_i64(apply(add, 3, 4))
    io.putc(' ')
    io.print_i64(apply(mul, 3, 4))
    io.putc(' ')
    io.print_i64(twice(inc, 5))
    io.putc('\n')

    var table: [2]Ops
    table[0].name = "add"
    table[0].fn = add
    table[1].name = "mul"
    table[1].fn = mul
    for i in 0..2 do
        io.print(table[i].name)
        io.print(": ")
        io.print_i64(table[i].fn(6, 7))
        io.putc('\n')
    end
    var none: BinOp = nil
    io.print_bool(none == nil)
    io.putc(' ')
    io.print_bool(table[0].fn != nil)
    io.putc('\n')
    return 0
end
