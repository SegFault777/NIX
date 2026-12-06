-- expect-error: requires language edition 2612d
-- nixc-args: --edition 2612c
proc main() -> i32 is
    a: while true do
        break a
    end
    return 0
end
