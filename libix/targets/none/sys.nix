-- SPDX-License-Identifier: GPL-3.0-or-later
-- Copyright (C) 2026 The NIX Authors
-- ix.sys for freestanding targets (x86_64-unknown-none): there is no operating
-- system.  Standard output and error are the first serial port (COM1, 0x3F8),
-- standard input is the same port, and "mapped" memory comes from a static heap.
module ix.sys

type timespec = struct
    sec: i64
    nsec: i64
end

const COM1: u16 = 0x3F8
const HEAP_SIZE: usize = 16777216

var heap: [16777216]u8
var heap_used: usize

-- Stop the processor (interrupts disabled, `hlt` forever).
pub proc exit(code: i32) is
    while true do
        halt()
    end
end

-- Send n bytes to the serial port; every descriptor is the same port.
pub proc write(fd: i32, buf: ^void, n: usize) -> i64 is
    val p: ^u8 = cast(^u8, buf)
    var i: usize = 0
    while i < n do
        while (inb(COM1 + 5) band 0x20) == 0 do
        end
        outb(COM1, p[i])
        i += 1
    end
    return cast(i64, n)
end

-- Read up to n bytes from the serial port; returns after the first byte
-- when no more is waiting.
pub proc read(fd: i32, buf: ^void, n: usize) -> i64 is
    val p: ^u8 = cast(^u8, buf)
    var i: usize = 0
    while i < n do
        if i > 0 and (inb(COM1 + 5) band 1) == 0 then
            return cast(i64, i)
        end
        while (inb(COM1 + 5) band 1) == 0 do
        end
        p[i] = inb(COM1)
        i += 1
    end
    return cast(i64, n)
end

-- Print "panic: <msg>" to the serial port and stop.
pub proc panic(msg: ^u8) is
    var n: usize = 0
    while msg[n] != 0 do
        n += 1
    end
    write(2, "panic: ", 7)
    write(2, msg, n)
    write(2, "\n", 1)
    exit(134)
end

-- There is no clock; programs that need one read hardware counters themselves.
pub proc time_ns() -> u64 is
    return 0
end

-- Hand out n bytes (16-byte aligned) from the static heap; nil when it is full.
pub proc mmap(n: usize) -> ^void is
    val size: usize = (n + 15) band (bnot cast(usize, 15))
    if size > HEAP_SIZE - heap_used then
        return nil
    end
    val p: ^void = cast(^void, @heap[heap_used])
    heap_used += size
    return p
end

-- Memory of the static heap is never returned.
pub proc munmap(p: ^void, n: usize) is
end
