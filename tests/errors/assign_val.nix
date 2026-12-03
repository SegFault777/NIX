-- expect-error: cannot assign to constant
proc main() -> i32 is
    val x: i32 = 1
    x = 2
    return 0
end
