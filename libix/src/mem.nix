-- SPDX-License-Identifier: GPL-3.0-or-later
-- Copyright (C) 2026 The NIX Authors
-- ix.mem: general purpose allocator, arenas and raw memory operations.
--
-- First-fit free-list allocator on top of mmap:
--   * small requests are carved from 1 MiB chunks, split and coalesced,
--   * large requests (>= LARGE) get a dedicated mapping.
-- Not thread-safe in NIX-2612b.
module ix.mem
use ix.sys

const ALIGN: usize = 16
const CHUNK: usize = 1048576
const LARGE: usize = 131072
const MAGIC_SMALL: u32 = 0x1A11C0DE
const MAGIC_LARGE: u32 = 0x1A11B16F

type block = struct
    size: usize
    next: ^block
    prev: ^block
    is_free: u32
    magic: u32
end

const HDR: usize = sizeof(block)

var list_head: ^block
var list_tail: ^block

proc align_up(n: usize) -> usize is
    return (n + ALIGN - 1) band bnot (ALIGN - 1)
end

proc payload(b: ^block) -> ^void is
    return cast(^u8, b) + HDR
end

proc header(p: ^void) -> ^block is
    return cast(^block, cast(^u8, p) - HDR)
end

proc adjacent(a: ^block, b: ^block) -> bool is
    return cast(^u8, a) + HDR + a^.size == cast(^u8, b)
end

-- Cut b into a block of n bytes plus a free remainder, if big enough.
proc split(b: ^block, n: usize) is
    if b^.size < n + HDR + ALIGN then
        return
    end
    val r: ^block = cast(^block, cast(^u8, b) + HDR + n)
    r^.size = b^.size - n - HDR
    r^.is_free = 1
    r^.magic = MAGIC_SMALL
    r^.prev = b
    r^.next = b^.next
    if b^.next != nil then
        b^.next^.prev = r
    else
        list_tail = r
    end
    b^.next = r
    b^.size = n
end

proc grow() -> ^block is
    val m: ^void = sys.mmap(CHUNK)
    if m == nil then
        return nil
    end
    val b: ^block = cast(^block, m)
    b^.size = CHUNK - HDR
    b^.is_free = 1
    b^.magic = MAGIC_SMALL
    b^.next = nil
    b^.prev = list_tail
    if list_tail != nil then
        list_tail^.next = b
    else
        list_head = b
    end
    list_tail = b
    return b
end

proc alloc_large(n: usize) -> ^void is
    val total: usize = (n + HDR + 4095) band bnot 4095
    val m: ^void = sys.mmap(total)
    if m == nil then
        return nil
    end
    val b: ^block = cast(^block, m)
    b^.size = total - HDR
    b^.is_free = 0
    b^.magic = MAGIC_LARGE
    b^.next = nil
    b^.prev = nil
    return payload(b)
end

-- Allocate n bytes (16-byte aligned); nil on failure.
pub proc alloc(n: usize) -> ^void is
    var size: usize = n
    if size == 0 then
        size = 1
    end
    val want: usize = align_up(size)
    if want < size then
        return nil
    end
    if want >= LARGE then
        return alloc_large(want)
    end
    var b: ^block = list_head
    while b != nil and not (b^.is_free != 0 and b^.size >= want) do
        b = b^.next
    end
    if b == nil then
        b = grow()
        if b == nil then
            return nil
        end
    end
    split(b, want)
    b^.is_free = 0
    return payload(b)
end

-- Release memory from alloc/calloc/realloc; free(nil) does nothing.
pub proc free(p: ^void) is
    if p == nil then
        return
    end
    var b: ^block = header(p)
    if b^.magic == MAGIC_LARGE then
        sys.munmap(b, b^.size + HDR)
        return
    end
    if b^.magic != MAGIC_SMALL then
        sys.panic("free: invalid pointer")
    end
    if b^.is_free != 0 then
        sys.panic("free: double free")
    end
    b^.is_free = 1
    while b^.next != nil and b^.next^.is_free != 0 and adjacent(b, b^.next) do
        val nb: ^block = b^.next
        b^.size += HDR + nb^.size
        b^.next = nb^.next
        if nb^.next != nil then
            nb^.next^.prev = b
        else
            list_tail = b
        end
    end
    if b^.prev != nil and b^.prev^.is_free != 0 and adjacent(b^.prev, b) then
        val a: ^block = b^.prev
        a^.size += HDR + b^.size
        a^.next = b^.next
        if b^.next != nil then
            b^.next^.prev = a
        else
            list_tail = a
        end
    end
end

pub proc calloc(count: usize, size: usize) -> ^void is
    if size != 0 and count > 0xFFFFFFFFFFFFFFFF / size then
        return nil
    end
    val n: usize = count * size
    val p: ^void = alloc(n)
    if p != nil then
        set(p, 0, n)
    end
    return p
end

pub proc realloc(p: ^void, n: usize) -> ^void is
    if p == nil then
        return alloc(n)
    end
    if n == 0 then
        free(p)
        return nil
    end
    val b: ^block = header(p)
    if b^.magic == MAGIC_SMALL and b^.size >= n then
        return p
    end
    val q: ^void = alloc(n)
    if q == nil then
        return nil
    end
    var keep: usize = b^.size
    if n < keep then
        keep = n
    end
    copy(q, p, keep)
    free(p)
    return q
end

-- Raw memory operations ------------------------------------------------

pub proc copy(dst: ^void, src: ^void, n: usize) -> ^void is
    val d: ^u8 = cast(^u8, dst)
    val s: ^u8 = cast(^u8, src)
    var i: usize = 0
    while i < n do
        d[i] = s[i]
        i += 1
    end
    return dst
end

-- Like copy, but the ranges may overlap.
pub proc move(dst: ^void, src: ^void, n: usize) -> ^void is
    val d: ^u8 = cast(^u8, dst)
    val s: ^u8 = cast(^u8, src)
    if d < s then
        copy(dst, src, n)
    else
        var i: usize = n
        while i > 0 do
            i -= 1
            d[i] = s[i]
        end
    end
    return dst
end

pub proc set(dst: ^void, value: u8, n: usize) -> ^void is
    val d: ^u8 = cast(^u8, dst)
    var i: usize = 0
    while i < n do
        d[i] = value
        i += 1
    end
    return dst
end

pub proc compare(a: ^void, b: ^void, n: usize) -> i32 is
    val x: ^u8 = cast(^u8, a)
    val y: ^u8 = cast(^u8, b)
    var i: usize = 0
    while i < n do
        if x[i] != y[i] then
            return cast(i32, x[i]) - cast(i32, y[i])
        end
        i += 1
    end
    return 0
end

-- Arena (region) allocator ------------------------------------------------

type arena_chunk = struct
    next: ^arena_chunk
    cap: usize
    used: usize
end

pub type arena = struct
    head: ^arena_chunk
    chunk_size: usize
end

const CHUNK_HDR: usize = (sizeof(arena_chunk) + 15) band bnot 15

pub proc arena_new(chunk_size: usize) -> ^arena is
    val a: ^arena = cast(^arena, alloc(sizeof(arena)))
    if a == nil then
        return nil
    end
    a^.head = nil
    a^.chunk_size = chunk_size
    if chunk_size == 0 then
        a^.chunk_size = 4096
    end
    return a
end

-- Bump-allocate n bytes (16-byte aligned) from the arena.
pub proc arena_alloc(a: ^arena, n: usize) -> ^void is
    var size: usize = n
    if size == 0 then
        size = 1
    end
    size = align_up(size)
    if a^.head == nil or a^.head^.cap - a^.head^.used < size then
        var cap: usize = a^.chunk_size
        if size > cap then
            cap = size
        end
        val c: ^arena_chunk = cast(^arena_chunk, alloc(CHUNK_HDR + cap))
        if c == nil then
            return nil
        end
        c^.cap = cap
        c^.used = 0
        c^.next = a^.head
        a^.head = c
    end
    val p: ^void = cast(^u8, a^.head) + CHUNK_HDR + a^.head^.used
    a^.head^.used += size
    return p
end

-- Release every chunk but keep the arena itself.
pub proc arena_reset(a: ^arena) is
    var c: ^arena_chunk = a^.head
    while c != nil do
        val next: ^arena_chunk = c^.next
        free(c)
        c = next
    end
    a^.head = nil
end

pub proc arena_free(a: ^arena) is
    if a == nil then
        return
    end
    arena_reset(a)
    free(a)
end
