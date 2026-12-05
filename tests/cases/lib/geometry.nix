-- SPDX-License-Identifier: GPL-3.0-or-later
-- Copyright (C) 2026 The NIX Authors
-- A user module: imported with `use lib.geometry` from a sibling file.
module lib.geometry

pub type Point = struct
    x: i32
    y: i32
end

pub const ORIGIN_X: i32 = 0

var created: i32

pub proc init(p: ^Point, x: i32, y: i32) is
    p^.x = x
    p^.y = y
    created += 1
end

pub proc dist2(a: ^Point, b: ^Point) -> i32 is
    val dx: i32 = a^.x - b^.x
    val dy: i32 = a^.y - b^.y
    return dx * dx + dy * dy
end

pub proc count() -> i32 is
    return created
end
