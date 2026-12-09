# libix reference

libix is the NIX runtime library, the counterpart of libc. It is **written in
NIX** and talks to the Linux kernel directly through the `syscall` intrinsic:
no libc, no C. In NIX code a module is imported with `use ix.<module>` and
functions are called as `<module>.<function>`. Every name documented here is `pub`. Only the procedures a program
actually uses end up in its executable.

## ix.mem

| Function | Description |
|----------|-------------|
| `alloc(n: usize) -> ^void` | Allocate `n` bytes, 16-byte aligned; `nil` on failure |
| `calloc(count, size) -> ^void` | Allocate zeroed memory; checks overflow |
| `realloc(p, n) -> ^void` | Resize; `realloc(nil, n)` = `alloc(n)`, `n = 0` frees |
| `free(p)` | Release; `free(nil)` is a no-op; double frees panic |
| `copy(dst, src, n)` | Copy bytes (no overlap) |
| `move(dst, src, n)` | Copy bytes (overlap allowed) |
| `set(dst, value: u8, n)` | Fill bytes |
| `compare(a, b, n) -> i32` | Lexicographic byte comparison |
| `arena_new(chunk_size) -> ^arena` | Create an arena |
| `arena_alloc(a, n) -> ^void` | Bump-allocate `n` bytes (16-byte aligned) |
| `arena_reset(a)` | Release all memory of the arena, keep the arena |
| `arena_free(a)` | Release the arena |

Type: `mem.arena`. `region` blocks create and free arenas for you.

## ix.str

NUL-terminated byte strings (`^u8`).

| Function | Description |
|----------|-------------|
| `len(s) -> usize` | Length without the terminator |
| `equal(a, b) -> bool` | Equality |
| `compare(a, b) -> i32` | Ordering (<0, 0, >0) |
| `copy(dst, src) -> ^u8` | Copy including terminator |
| `append(dst, src) -> ^u8` | Append `src` to `dst` |
| `find_char(s, c) -> ^u8` | First occurrence or `nil` |
| `dup(s) -> ^u8` | Heap copy; free with `mem.free` |
| `to_i64(s) -> i64` | Parse a decimal integer |
| `from_i64(buf, cap, v) -> usize` | Format; returns length, 0 if `cap` too small |

## ix.io

Unbuffered I/O on file descriptors 0 (stdin), 1 (stdout), 2 (stderr).

| Function | Description |
|----------|-------------|
| `print(s)`, `println(s)` | Write a string to stdout |
| `eprint(s)`, `eprintln(s)` | Write a string to stderr |
| `putc(c: u8)` | Write one byte |
| `print_i64(v)`, `print_u64(v)` | Decimal output |
| `print_hex(v: u64)` | Output as `0x...` |
| `print_bool(v)` | `true` or `false` |
| `write(fd, buf, n) -> i64` | Write bytes |
| `read(fd, buf, n) -> i64` | Read bytes |
| `read_line(buf, cap) -> i64` | Read a line; length, or -1 at EOF |

| `print_bytes(s: []u8)`, `println_bytes(s: []u8)` | Write a byte slice (2612d) |

## ix.target (2612e, generated)

`ARCH`, `OS`, `PTR_BITS`, `PTR_SIZE`, `CPU_LEVEL` and the constants `ARCH_*`, `OS_*`
describe the compilation target, see [spec 2612e, E4](language-specification-2612e.md).
`ix.sys` has a freestanding version in `libix/targets/none/` (serial port COM1, static
16 MiB heap) that is chosen automatically for `x86_64-unknown-none`; the interface is the same.

## ix.vec (2612d)

`Vec[T]` is a growable array (`data`, `len`, `cap`). All procedures are generic.

| Function | Description |
|----------|-------------|
| `new[T]() -> Vec[T]` | Empty vector, no allocation; write `vec.new[i32]()` |
| `push(v: ^Vec[T], x: T)` | Append, growing the storage when needed |
| `pop(v: ^Vec[T]) -> T` | Remove and return the last element (the vector must not be empty; not checked) |
| `items(v: ^Vec[T]) -> []T` | Slice over the current elements (invalid after the next `push`) |
| `clear(v)`, `free(v)` | Set the length to 0 / release the storage |

## ix.slice (2612d)

| Function | Description |
|----------|-------------|
| `copy[T](dst: []T, src: []T) -> usize` | Copy `min(dst.len, src.len)` elements; returns the count |
| `fill[T](s: []T, value: T)` | Set every element |
| `reverse[T](s: []T)` | Reverse in place |
| `sort[T](s: []T, less: proc(T, T) -> bool)` | In-place quicksort with insertion sort for short ranges |

## ix.math

Integer helpers on `i64`: `abs`, `min`, `max`, `clamp(v, lo, hi)`,
`ipow(base, exp: u32)`, `gcd`.

## ix.sys

| Function | Description |
|----------|-------------|
| `exit(code: i32)` | Terminate immediately |
| `write(fd, buf, n) -> i64` | `write(2)` that retries until all bytes are written |
| `read(fd, buf, n) -> i64` | `read(2)` |
| `panic(msg)` | Print `panic: msg` to stderr and abort (exit 134) |
| `time_ns() -> u64` | Monotonic clock in nanoseconds |
| `mmap(n) -> ^void`, `munmap(p, n)` | Anonymous memory mappings |

## Thread safety

libix NIX-2612b is single-threaded: the allocator uses global state without
locking.
