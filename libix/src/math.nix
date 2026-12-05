-- SPDX-License-Identifier: GPL-3.0-or-later
-- Copyright (C) 2026 The NIX Authors
-- ix.math: small integer helpers.
module ix.math

pub proc abs(v: i64) -> i64 is
    if v < 0 then
        return -v
    end
    return v
end

pub proc min(a: i64, b: i64) -> i64 is
    if a < b then
        return a
    end
    return b
end

pub proc max(a: i64, b: i64) -> i64 is
    if a > b then
        return a
    end
    return b
end

pub proc clamp(v: i64, lo: i64, hi: i64) -> i64 is
    return min(max(v, lo), hi)
end

pub proc ipow(base: i64, exp: u32) -> i64 is
    var result: i64 = 1
    var b: i64 = base
    var e: u32 = exp
    while e != 0 do
        if e band 1 != 0 then
            result *= b
        end
        b *= b
        e = e shr 1
    end
    return result
end

pub proc gcd(a: i64, b: i64) -> i64 is
    var x: i64 = abs(a)
    var y: i64 = abs(b)
    while y != 0 do
        val t: i64 = x % y
        x = y
        y = t
    end
    return x
end
