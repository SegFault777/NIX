-- struct values: parameters, results, literals, array literals, many arguments
use ix.io

type Vec = struct
    x: i64
    y: i64
end

type Rect = struct
    min: Vec
    max: Vec
    tag: u8
end

proc vec(x: i64, y: i64) -> Vec is
    return Vec { x: x, y: y }
end

proc add(a: Vec, b: Vec) -> Vec is
    return Vec { x: a.x + b.x, y: a.y + b.y }
end

proc scale(v: Vec, k: i64) -> Vec is
    var r: Vec = v
    r.x *= k
    r.y *= k
    return r
end

proc area(r: Rect) -> i64 is
    return (r.max.x - r.min.x) * (r.max.y - r.min.y)
end

proc touch(v: Vec) -> i64 is
    var local: Vec = v
    local.x = 999            -- modifies the private copy only
    return local.x
end

proc many(a: i64, b: i64, c: i64, d: i64, e: i64, f: i64, g: i64, h: i64, i: i64) -> i64 is
    return a + b * 2 + c * 3 + d * 4 + e * 5 + f * 6 + g * 7 + h * 8 + i * 9
end

proc show(v: Vec) is
    io.putc('(')
    io.print_i64(v.x)
    io.print(", ")
    io.print_i64(v.y)
    io.print(")\n")
end

proc main() -> i32 is
    val a = vec(1, 2)
    val b = Vec { x: 10, y: 20 }
    show(add(a, b))
    show(scale(add(a, b), 3))
    var r: Rect = Rect { min: vec(0, 0), max: Vec { x: 4, y: 5 }, tag: 7 }
    io.print_i64(area(r))
    io.putc(' ')
    io.print_i64(r.tag)
    io.putc('\n')
    var v: Vec = vec(5, 6)
    io.print_i64(touch(v))
    io.putc(' ')
    io.print_i64(v.x)
    io.putc('\n')
    val nums = [4]i64 { 10, 20, 30 }
    io.print_i64(nums[0] + nums[1] + nums[2] + nums[3])
    io.putc('\n')
    io.print_i64(many(1, 2, 3, 4, 5, 6, 7, 8, 9))
    io.putc('\n')
    var arr: [3]Vec
    arr[1] = vec(7, 8)
    arr[2] = add(arr[1], arr[1])
    show(arr[2])
    return 0
end
