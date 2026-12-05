-- expect-error: cast enums to an integer first
type C = enum
    a
    b
end
proc main() -> i32 is
    val x = C.a + C.b
    return 0
end
