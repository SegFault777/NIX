-- expect-trap: index or slice bound
proc main() -> i32 is
    var a: [4]i32
    val s: []i32 = a[0..2]
    return s[2]
end
