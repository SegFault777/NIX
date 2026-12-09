-- expect-error: array '.len' requires language edition 2612e
-- nixc-args: --edition 2612d
proc main() -> i32 is
    var a: [4]i32
    return cast(i32, a.len)
end
