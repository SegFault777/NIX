-- expect-error: not available on a target without an operating system
-- nixc-args: --target x86_64-unknown-none
proc main() -> i32 is
    return cast(i32, syscall(39))
end
