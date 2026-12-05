-- SPDX-License-Identifier: GPL-3.0-or-later
-- Copyright (C) 2026 The NIX Authors
-- ix.str: NUL-terminated byte strings.
module ix.str
use ix.mem

pub proc len(s: ^u8) -> usize is
    var n: usize = 0
    while s[n] != 0 do
        n += 1
    end
    return n
end

pub proc compare(a: ^u8, b: ^u8) -> i32 is
    var i: usize = 0
    while a[i] != 0 and a[i] == b[i] do
        i += 1
    end
    return cast(i32, a[i]) - cast(i32, b[i])
end

pub proc equal(a: ^u8, b: ^u8) -> bool is
    return compare(a, b) == 0
end

pub proc copy(dst: ^u8, src: ^u8) -> ^u8 is
    var i: usize = 0
    while src[i] != 0 do
        dst[i] = src[i]
        i += 1
    end
    dst[i] = 0
    return dst
end

pub proc append(dst: ^u8, src: ^u8) -> ^u8 is
    copy(dst + len(dst), src)
    return dst
end

-- First occurrence of c in s, or nil.
pub proc find_char(s: ^u8, c: u8) -> ^u8 is
    var i: usize = 0
    while s[i] != 0 do
        if s[i] == c then
            return s + i
        end
        i += 1
    end
    if c == 0 then
        return s + i
    end
    return nil
end

-- Heap copy of s; release with mem.free.
pub proc dup(s: ^u8) -> ^u8 is
    val n: usize = len(s) + 1
    val p: ^u8 = cast(^u8, mem.alloc(n))
    if p != nil then
        mem.copy(p, s, n)
    end
    return p
end

pub proc to_i64(s: ^u8) -> i64 is
    var neg: bool = false
    var v: i64 = 0
    var i: usize = 0
    if s[0] == '-' then
        neg = true
        i = 1
    end
    while s[i] >= '0' and s[i] <= '9' do
        v = v * 10 + cast(i64, s[i] - '0')
        i += 1
    end
    if neg then
        return -v
    end
    return v
end

-- Write v as decimal into buf; returns the length, or 0 if cap is too small.
pub proc from_i64(buf: ^u8, cap: usize, v: i64) -> usize is
    var tmp: [24]u8
    var n: usize = 0
    var u: u64 = cast(u64, v)
    if v < 0 then
        u = 0 - cast(u64, v)
    end
    var more: bool = true
    while more do
        tmp[n] = cast(u8, 48 + u % 10)
        n += 1
        u = u / 10
        if u == 0 then
            more = false
        end
    end
    if v < 0 then
        tmp[n] = '-'
        n += 1
    end
    if n + 1 > cap then
        return 0
    end
    var count: usize = 0
    while n > 0 do
        n -= 1
        buf[count] = tmp[n]
        count += 1
    end
    buf[count] = 0
    return count
end
