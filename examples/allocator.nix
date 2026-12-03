-- SPDX-License-Identifier: GPL-3.0-or-later
-- Copyright (C) 2026 The NIX Authors
-- Stress the libix allocator: many allocations, frees, and a large block.
use ix.io
use ix.mem
use ix.sys

proc main() -> i32 is
    var slots: [64]^u8
    for round in 0..50 do
        for i in 0..64 do
            slots[i] = cast(^u8, mem.alloc(16 + i * 8))
            mem.set(slots[i], cast(u8, i), 16 + i * 8)
        end
        for i in 0..64 do
            if slots[i]^ != cast(u8, i) then
                sys.panic("allocator corrupted memory")
            end
            mem.free(slots[i])
        end
    end

    val big: ^u8 = cast(^u8, mem.calloc(1000000, 1))
    big[999999] = 7
    val grown: ^u8 = cast(^u8, mem.realloc(big, 3000000))
    if grown[999999] != 7 or grown[10] != 0 then
        sys.panic("realloc lost data")
    end
    mem.free(grown)
    io.println("allocator ok")
    return 0
end
