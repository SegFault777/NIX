-- expect-error: cannot infer type parameter
-- nixc-args: --edition 2612d
proc make[T]() -> i32 is
    return 1
end
proc main() -> i32 is
    return make()
end
