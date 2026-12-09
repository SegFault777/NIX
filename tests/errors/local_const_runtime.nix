-- expect-error: must be a constant
proc f() -> i32 is
    return 1
end
proc main() -> i32 is
    const k: i32 = f()
    return k
end
