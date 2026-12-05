-- expect-error: cannot modify constant
proc main() -> i32 is
    for i in 0..3 do
        i = 5
    end
    return 0
end
