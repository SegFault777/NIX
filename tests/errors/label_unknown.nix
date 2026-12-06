-- expect-error: no enclosing loop is labeled
-- nixc-args: --edition 2612d
proc main() -> i32 is
    while true do
        break nope
    end
    return 0
end
