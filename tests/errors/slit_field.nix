-- expect-error: has no field
type P = struct
    x: i32
end
proc main() -> i32 is
    val p = P { z: 1 }
    return 0
end
