-- SPDX-License-Identifier: GPL-3.0-or-later
-- Copyright (C) 2026 The NIX Authors
-- ix.sys: process control and raw Linux x86-64 system calls.
module ix.sys

type timespec = struct
    sec: i64
    nsec: i64
end

-- Terminate the process immediately (exit_group).
pub proc exit(code: i32) is
    syscall(231, code)
end

-- Write n bytes to fd; returns the byte count or -1.
pub proc write(fd: i32, buf: ^void, n: usize) -> i64 is
    val p: ^u8 = cast(^u8, buf)
    var done: usize = 0
    while done < n do
        val r: i64 = syscall(1, fd, p + done, n - done)
        if r < 0 then
            return -1
        end
        done += cast(usize, r)
    end
    return cast(i64, done)
end

-- Read up to n bytes from fd; returns bytes read, 0 at EOF, -1 on error.
pub proc read(fd: i32, buf: ^void, n: usize) -> i64 is
    val r: i64 = syscall(0, fd, buf, n)
    if r < 0 then
        return -1
    end
    return r
end

-- Print "panic: <msg>" to stderr and abort.
pub proc panic(msg: ^u8) is
    var n: usize = 0
    while msg[n] != 0 do
        n += 1
    end
    write(2, "panic: ", 7)
    write(2, msg, n)
    write(2, "\n", 1)
    syscall(62, syscall(39), 6)
    exit(134)
end

-- Monotonic clock in nanoseconds.
pub proc time_ns() -> u64 is
    var ts: timespec
    syscall(228, 1, @ts)
    return cast(u64, ts.sec) * 1000000000 + cast(u64, ts.nsec)
end

-- Map n bytes of anonymous read/write memory; nil on failure.
pub proc mmap(n: usize) -> ^void is
    val r: i64 = syscall(9, 0, n, 3, 34, -1, 0)
    if r < 0 then
        return nil
    end
    return cast(^void, r)
end

pub proc munmap(p: ^void, n: usize) is
    syscall(11, p, n)
end
