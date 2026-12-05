-- expect-error: duplicate 'when' value
proc main() -> i32 is
    match 1 do
        when 1 then
            return 1
        when 1 then
            return 2
    end
    return 0
end
