-- expect-error: requires language edition 2612d
-- nixc-args: --edition 2612c
proc main() -> i32 is
    for i in 0..=3 do
    end
    return 0
end
