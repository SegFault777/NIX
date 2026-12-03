-- expect-error: accessed through a pointer
type P = struct
    x: i32
end
proc main() -> i32 is
    var p: P
    val q: ^P = @p
    return q.x
end
