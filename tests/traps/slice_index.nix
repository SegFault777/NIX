-- expect-trap: index or slice bound
proc main() -> i32 is
    var a: [4]i32
    val s: []i32 = a
    var i: usize = 4
    return s[i]
end
