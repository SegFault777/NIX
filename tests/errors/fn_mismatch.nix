-- expect-error: cannot use
proc f(a: i32) -> i32 is
    return a
end
proc main() -> i32 is
    val g: proc(i32, i32) -> i32 = f
    return 0
end
