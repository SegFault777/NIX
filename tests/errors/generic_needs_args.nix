-- expect-error: needs type arguments
-- nixc-args: --edition 2612d
type Box[T] = struct
    v: T
end
proc main() -> i32 is
    var b: Box
    return 0
end
