-- expect-error: requires language edition 2612e
-- nixc-args: --edition 2612d
proc main() -> i32 is
    var x: i32 = 7
    x %= 3
    return x
end
