-- ix.slice: generic helpers for slices.
module ix.slice

-- Copy min(dst.len, src.len) elements; returns how many were copied.
pub proc copy[T](dst: []T, src: []T) -> usize is
    var n: usize = dst.len
    if src.len < n then
        n = src.len
    end
    for i in 0..n do
        dst[i] = src[i]
    end
    return n
end

pub proc fill[T](s: []T, value: T) is
    for i in 0..s.len do
        s[i] = value
    end
end

pub proc reverse[T](s: []T) is
    var i: usize = 0
    var j: usize = s.len
    while i + 1 < j do
        j -= 1
        val t = s[i]
        s[i] = s[j]
        s[j] = t
        i += 1
    end
end

-- Sort in place with the ordering `less` (insertion sort for short slices,
-- otherwise quicksort).
pub proc sort[T](s: []T, less: proc(T, T) -> bool) is
    if s.len < 2 then
        return
    end
    if s.len <= 12 then
        for i in 1..s.len do
            val x = s[i]
            var j: usize = i
            while j > 0 and less(x, s[j - 1]) do
                s[j] = s[j - 1]
                j -= 1
            end
            s[j] = x
        end
        return
    end
    val pivot = s[s.len / 2]
    var lo: usize = 0
    var hi: usize = s.len - 1
    loop
        while less(s[lo], pivot) do
            lo += 1
        end
        while less(pivot, s[hi]) do
            hi -= 1
        end
        if lo >= hi then
            break
        end
        val t = s[lo]
        s[lo] = s[hi]
        s[hi] = t
        lo += 1
        hi -= 1
    end
    sort(s[0..lo], less)
    sort(s[lo..], less)
end
