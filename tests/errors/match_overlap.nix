-- expect-error: overlapping
-- nixc-args: --edition 2612d
proc main() -> i32 is
    match 3 do
        when 1..=5 then
            return 1
        when 4..=8 then
            return 2
    end
    return 0
end
