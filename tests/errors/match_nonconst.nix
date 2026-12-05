-- expect-error: must be a constant
proc main() -> i32 is
    var k: i32 = 3
    match 1 do
        when k then
            return 1
    end
    return 0
end
