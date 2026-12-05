-- expect-error: not allowed inside a defer block
proc main() -> i32 is
    defer return 1
    return 0
end
