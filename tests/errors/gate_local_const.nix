-- expect-error: local 'const' requires language edition 2612e
-- nixc-args: --edition 2612d
proc main() -> i32 is
    const k: i32 = 3
    return k
end
