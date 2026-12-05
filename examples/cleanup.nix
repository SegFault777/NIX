-- defer, loop, break/continue unwinding, regions
use ix.io
use ix.mem

proc say(s: ^u8) is
    io.println(s)
end

proc order() is
    defer say("deferred 1")
    defer say("deferred 2")
    say("body")
end

proc early(n: i32) -> i32 is
    defer say("early cleanup")
    if n > 0 then
        return n * 2
    end
    say("not early")
    return 0
end

proc loops() -> i64 is
    var sum: i64 = 0
    var i: i64 = 0
    loop
        i += 1
        defer do
            sum += 100
        end
        if i == 2 then
            continue
        end
        if i > 4 then
            break
        end
        sum += i
    end
    return sum
end

proc arena_demo() -> i64 is
    var total: i64 = 0
    region outer do
        for i in 0..3 do
            region inner do
                val p: ^i64 = cast(^i64, mem.arena_alloc(inner, 8))
                p^ = i + 1
                total += p^
                if i == 1 then
                    break
                end
            end
        end
        val q: ^i64 = cast(^i64, mem.arena_alloc(outer, 8))
        q^ = 1000
        total += q^
    end
    return total
end

proc main() -> i32 is
    order()
    io.print_i64(early(4))
    io.putc('\n')
    io.print_i64(early(0))
    io.putc('\n')
    io.print_i64(loops())
    io.putc('\n')
    io.print_i64(arena_demo())
    io.putc('\n')
    return 0
end
