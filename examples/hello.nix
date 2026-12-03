-- SPDX-License-Identifier: GPL-3.0-or-later
-- Copyright (C) 2026 The NIX Authors
-- The classic first program.
module hello
use ix.io

proc main() -> i32 is
    io.println("Hello, NIX!")
    return 0
end
