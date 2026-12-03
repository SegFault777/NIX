-- SPDX-License-Identifier: GPL-3.0-or-later
-- Copyright (C) 2026 The NIX Authors
-- FizzBuzz with word operators and a range loop.
use ix.io

proc main() -> i32 is
    for i in 1..16 do
        if i % 15 == 0 then
            io.println("FizzBuzz")
        elif i % 3 == 0 then
            io.println("Fizz")
        elif i % 5 == 0 then
            io.println("Buzz")
        else
            io.print_i64(i)
            io.putc('\n')
        end
    end
    return 0
end
