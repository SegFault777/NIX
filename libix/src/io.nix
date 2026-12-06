-- SPDX-License-Identifier: GPL-3.0-or-later
-- Copyright (C) 2026 The NIX Authors
-- ix.io: unbuffered console and file-descriptor I/O.
module ix.io
use ix.str
use ix.sys

pub proc write(fd: i32, buf: ^void, n: usize) -> i64 is
    return sys.write(fd, buf, n)
end

pub proc read(fd: i32, buf: ^void, n: usize) -> i64 is
    return sys.read(fd, buf, n)
end

pub proc print(s: ^u8) is
    sys.write(1, s, str.len(s))
end

pub proc println(s: ^u8) is
    print(s)
    putc('\n')
end

pub proc eprint(s: ^u8) is
    sys.write(2, s, str.len(s))
end

pub proc eprintln(s: ^u8) is
    eprint(s)
    sys.write(2, "\n", 1)
end

pub proc putc(c: u8) is
    var b: u8 = c
    sys.write(1, @b, 1)
end

pub proc print_i64(v: i64) is
    var tmp: [24]u8
    val n: usize = str.from_i64(@tmp[0], 24, v)
    sys.write(1, @tmp[0], n)
end

pub proc print_u64(v: u64) is
    var tmp: [24]u8
    var out: [24]u8
    var n: usize = 0
    var x: u64 = v
    var more: bool = true
    while more do
        tmp[n] = cast(u8, 48 + x % 10)
        n += 1
        x = x / 10
        if x == 0 then
            more = false
        end
    end
    for i in 0..n do
        out[i] = tmp[n - 1 - i]
    end
    sys.write(1, @out[0], n)
end

pub proc print_hex(v: u64) is
    val digits: ^u8 = "0123456789abcdef"
    var tmp: [16]u8
    var n: usize = 0
    var x: u64 = v
    var more: bool = true
    while more do
        tmp[n] = digits[x band 15]
        n += 1
        x = x shr 4
        if x == 0 then
            more = false
        end
    end
    print("0x")
    while n > 0 do
        n -= 1
        putc(tmp[n])
    end
end

pub proc print_bool(v: bool) is
    if v then
        print("true")
    else
        print("false")
    end
end

-- Read one line (without '\n') into buf; returns its length or -1 at EOF.
pub proc read_line(buf: ^u8, cap: usize) -> i64 is
    if cap == 0 then
        return -1
    end
    var n: usize = 0
    var c: u8 = 0
    var go: bool = true
    while go do
        val r: i64 = sys.read(0, @c, 1)
        if r <= 0 then
            if n == 0 then
                return -1
            end
            go = false
        elif c == '\n' then
            go = false
        elif n + 1 < cap then
            buf[n] = c
            n += 1
        end
    end
    buf[n] = 0
    return cast(i64, n)
end

-- Write the bytes of a slice to stdout.
pub proc print_bytes(s: []u8) is
    sys.write(1, s.ptr, s.len)
end

pub proc println_bytes(s: []u8) is
    print_bytes(s)
    putc('\n')
end
