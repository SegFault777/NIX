-- slices: conversion, slicing, bounds-checked indexing, for-each, strings
use ix.io

type Bag = struct
    items: []i32
    name: []u8
end

proc sum(s: []i32) -> i64 is
    var total: i64 = 0
    for x in s do
        total += x
    end
    return total
end

proc head(s: []i32, n: usize) -> []i32 is
    return s[0..n]
end

proc tail(s: []i32) -> []i32 is
    return s[1..]
end

proc show(label: []u8, s: []i32) is
    io.write(1, label.ptr, label.len)
    io.print(" [")
    for i, x in s do
        if i > 0 then
            io.print(", ")
        end
        io.print_i64(x)
    end
    io.print("] len=")
    io.print_u64(s.len)
    io.putc('\n')
end

proc main() -> i32 is
    var arr: [6]i32
    for i in 0..6 do
        arr[i] = cast(i32, (i + 1) * 10)
    end
    val all: []i32 = arr
    show("all ", all)
    show("mid ", arr[2..5])
    show("head", head(all, 2))
    show("tail", tail(tail(all)))
    show("incl", all[1..=3])
    show("rest", all[4..])
    show("pre ", all[..2])
    io.print_i64(sum(all))
    io.putc(' ')
    io.print_i64(sum(all[1..4]))
    io.putc(' ')
    io.print_i64(sum(arr))
    io.putc('\n')

    var b: Bag = Bag { items: arr[0..3], name: "bag" }
    b.items[1] = 99
    io.print_i64(arr[1])
    io.putc(' ')
    io.print_u64(b.name.len)
    io.putc(' ')
    io.print_i64(b.name[0])
    io.putc('\n')

    var words: [3][]u8
    words[0] = "alpha"
    words[1] = "be"
    words[2] = "c"
    var chars: u64 = 0
    for w in words do
        chars += w.len
    end
    io.print_u64(chars)
    io.putc('\n')

    val empty: []i32 = all[3..3]
    io.print_u64(empty.len)
    io.putc(' ')
    io.print_i64(sum(empty))
    io.putc('\n')

    var k: usize = 4
    io.print_i64(all[k] + all[k + 1])
    io.putc('\n')
    return 0
end
