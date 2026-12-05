-- expect-error: cannot compare
type C = enum
    a
end
proc main() -> i32 is
    var c: C = C.a
    if c == 1 then
        return 1
    end
    return 0
end
