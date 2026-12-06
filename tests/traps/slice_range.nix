-- expect-trap: index or slice bound
proc main() -> i32 is
    var a: [4]i32
    var hi: usize = 5
    val s = a[1..hi]
    return cast(i32, s.len)
end
