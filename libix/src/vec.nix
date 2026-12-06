-- ix.vec: a growable array, generic over the element type.
--
--   var v = vec.new[i32]()
--   vec.push(@v, 42)
--   io.print_i64(v.data[0])
--   vec.free(@v)
module ix.vec
use ix.mem

pub type Vec[T] = struct
    data: ^T
    len: usize
    cap: usize
end

-- An empty vector; the element type is given explicitly: vec.new[i32]().
pub proc new[T]() -> Vec[T] is
    return Vec[T] { data: nil, len: 0, cap: 0 }
end

-- Append x, growing the storage when it is full.
pub proc push[T](v: ^Vec[T], x: T) is
    if v^.len == v^.cap then
        var ncap: usize = v^.cap * 2
        if ncap == 0 then
            ncap = 4
        end
        v^.data = cast(^T, mem.realloc(v^.data, ncap * sizeof(T)))
        v^.cap = ncap
    end
    v^.data[v^.len] = x
    v^.len += 1
end

-- Remove and return the last element (the vector must not be empty).
pub proc pop[T](v: ^Vec[T]) -> T is
    v^.len -= 1
    return v^.data[v^.len]
end

-- The elements as a slice (valid until the next push).
pub proc items[T](v: ^Vec[T]) -> []T is
    var s: []T
    s.ptr = v^.data
    s.len = v^.len
    return s
end

pub proc clear[T](v: ^Vec[T]) is
    v^.len = 0
end

pub proc free[T](v: ^Vec[T]) is
    mem.free(v^.data)
    v^.data = nil
    v^.len = 0
    v^.cap = 0
end
