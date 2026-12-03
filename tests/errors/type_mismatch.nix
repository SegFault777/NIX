-- expect-error: cannot use ^u8 where i32 is expected
proc main() -> i32 is
    val x: i32 = "text"
    return 0
end
