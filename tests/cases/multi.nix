-- SPDX-License-Identifier: GPL-3.0-or-later
-- Copyright (C) 2026 The NIX Authors
-- Multi-file program with a user-defined module.
use ix.io
use lib.geometry

proc main() -> i32 is
    var a: geometry.Point
    var b: geometry.Point
    geometry.init(@a, 1, 2)
    geometry.init(@b, 4, 6)
    io.print_i64(geometry.dist2(@a, @b))
    io.putc(' ')
    io.print_i64(geometry.count())
    io.putc(' ')
    io.print_i64(geometry.ORIGIN_X)
    io.putc('\n')
    return 0
end
