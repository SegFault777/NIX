-- expect-error: defined in terms of itself
type A = struct
    a: A
end
proc main() -> i32 is
    return 0
end
