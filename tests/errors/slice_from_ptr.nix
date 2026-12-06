-- expect-error: cannot use
-- nixc-args: --edition 2612d
proc main() -> i32 is
    var x: i32
    val p: ^i32 = @x
    val s: []i32 = p
    return 0
end
