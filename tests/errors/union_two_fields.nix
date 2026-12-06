-- expect-error: at most one field
-- nixc-args: --edition 2612d
type U = union
    a: i32
    b: u8
end
proc main() -> i32 is
    val u = U { a: 1, b: 2 }
    return 0
end
