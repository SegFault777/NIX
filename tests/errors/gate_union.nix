-- expect-error: reserved for a future edition
-- nixc-args: --edition 2612c
type U = union
    a: i32
end
proc main() -> i32 is
    return 0
end
