-- expect-error: requires language edition 2612d
-- nixc-args: --edition 2612c
proc id[T](x: T) -> T is
    return x
end
proc main() -> i32 is
    return 0
end
