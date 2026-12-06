-- generic procedures and types, ix.vec, ix.slice
use ix.io
use ix.slice as sl
use ix.vec

pub type Pair[A, B] = struct
    first: A
    second: B
end

type Node[T] = struct
    value: T
    next: ^Node[T]
end

proc larger[T](a: T, b: T) -> T is
    return if a > b then a else b end
end

proc swap[T](a: ^T, b: ^T) is
    val t = a^
    a^ = b^
    b^ = t
end

proc make_pair[A, B](a: A, b: B) -> Pair[A, B] is
    return Pair[A, B] { first: a, second: b }
end

proc sum_by[T](s: []T, f: proc(T) -> i64) -> i64 is
    var total: i64 = 0
    for x in s do
        total += f(x)
    end
    return total
end

proc size_of_t[T]() -> usize is
    return sizeof(T)
end

proc twice(x: i32) -> i64 is
    return x * 2
end

proc by_len(p: Pair[i32, i32]) -> i64 is
    return p.first + p.second
end

proc less_int(a: i32, b: i32) -> bool is
    return a < b
end

proc greater_i64(a: i64, b: i64) -> bool is
    return a > b
end

proc main() -> i32 is
    io.print_i64(larger(3, 9))
    io.putc(' ')
    io.print_i64(larger[i64](-4, -7))
    io.putc(' ')
    var a: i32 = 1
    var b: i32 = 2
    swap(@a, @b)
    io.print_i64(a * 10 + b)
    io.putc(' ')
    val p = make_pair(7, true)
    io.print_i64(p.first)
    io.print_bool(p.second)
    io.putc(' ')
    io.print_u64(size_of_t[Pair[u8, i64]]())
    io.putc(' ')
    io.print_u64(size_of_t[^u8]())
    io.putc('\n')

    var v = vec.new[i32]()
    for i in 0..20 do
        vec.push(@v, cast(i32, (i * 7) % 11))
    end
    io.print_u64(v.len)
    io.putc(' ')
    io.print_i64(vec.pop(@v))
    io.putc(' ')
    io.print_i64(sum_by(vec.items(@v), twice))
    io.putc('\n')
    sl.sort(vec.items(@v), less_int)
    for i, x in vec.items(@v) do
        io.print_i64(x)
        io.putc(' ')
    end
    io.putc('\n')
    vec.free(@v)

    var nums: [5]i64
    for i in 0..5 do
        nums[i] = (i * 37) % 11
    end
    sl.sort(nums, greater_i64)
    sl.reverse(nums[1..4])
    for x in nums do
        io.print_i64(x)
        io.putc(' ')
    end
    io.putc('\n')

    var node: Node[i64] = Node[i64] { value: 5, next: nil }
    var head: Node[i64] = Node[i64] { value: 1, next: @node }
    io.print_i64(head.value + head.next^.value)
    io.putc(' ')
    io.print_i64(by_len(Pair[i32, i32] { first: 4, second: 5 }))
    io.putc('\n')
    return 0
end
