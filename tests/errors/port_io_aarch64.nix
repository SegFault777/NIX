-- expect-error: exists only on x86 targets
-- nixc-args: --target aarch64
proc main() -> i32 is
    outb(1, 2)
    return 0
end
