-- SPDX-License-Identifier: GPL-3.0-or-later
-- Copyright (C) 2026 The NIX Authors
-- Raw Linux system calls: the `syscall` intrinsic is how libix talks to the kernel.
module syscall_demo

proc main() -> i32 is
    val msg: ^u8 = "written with a raw write(2) syscall\n"
    syscall(1, 1, msg, 36)       -- write(fd=1, buf, len)
    if syscall(39) > 0 then   -- getpid()
        return 0
    end
    return 1
end
