-- expect-error: has the fields
-- nixc-args: --edition 2612d
proc main() -> i32 is
    var s: []i32
    return s.size
end
