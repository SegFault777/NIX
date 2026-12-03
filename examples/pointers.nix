-- SPDX-License-Identifier: GPL-3.0-or-later
-- Copyright (C) 2026 The NIX Authors
-- Pointers: address-of is `@x`, dereference is `p^`.
use ix.io
use ix.mem

type Node = struct
    value: i32
    next: ^Node
end

proc push(head: ^Node, value: i32) -> ^Node is
    val n: ^Node = cast(^Node, mem.alloc(sizeof(Node)))
    n^.value = value
    n^.next = head
    return n
end

proc swap(a: ^i32, b: ^i32) is
    val t = a^
    a^ = b^
    b^ = t
end

proc main() -> i32 is
    var x: i32 = 1
    var y: i32 = 2
    swap(@x, @y)
    io.print_i64(x)
    io.putc(' ')
    io.print_i64(y)
    io.putc('\n')

    var list: ^Node = nil
    for i in 0..5 do
        list = push(list, cast(i32, i * i))
    end

    var cur: ^Node = list
    while cur != nil do
        io.print_i64(cur^.value)
        io.putc(' ')
        val next = cur^.next
        mem.free(cur)
        cur = next
    end
    io.putc('\n')
    return 0
end
