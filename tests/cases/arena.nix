-- SPDX-License-Identifier: GPL-3.0-or-later
-- Copyright (C) 2026 The NIX Authors
-- Regions free everything allocated from them when the block ends,
-- even on `return` or `break`.
use ix.io
use ix.mem
use ix.str

proc main(argc: i32, argv: ^^u8) -> i32 is
    region r do
        var total: i64 = 0
        for i in 0..1000 do
            val p: ^i64 = cast(^i64, mem.arena_alloc(r, sizeof(i64)))
            p^ = i
            total += p^
        end
        io.print_i64(total)
        io.putc('\n')
    end

    var buf: [32]u8
    str.from_i64(@buf[0], 32, -12345)
    io.println(@buf[0])
    io.print_i64(argc)
    io.putc('\n')
    return 0
end
