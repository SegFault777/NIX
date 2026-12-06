# libix internals

libix is plain NIX (`libix/src/*.nix`), one file per module, built on the
`syscall` intrinsic. Only the documented API is `pub`; helpers such as
`align_up`, `split` and `grow` are private to `ix.mem`. It is compiled together with every program; unused
procedures are dropped by reachability analysis.

## Generic modules (2612d)

`vec.nix` (`Vec[T]`: `data`, `len`, `cap`, doubling growth starting at 4 via
`mem.realloc`) and `slice.nix` (`copy fill reverse sort`) are generic NIX code;
they are instantiated per element type in the program that uses them.
`sort` is a quicksort that falls back to insertion sort for short ranges and
takes a `proc(T, T) -> bool`. `io.print_bytes` writes `s.ptr`, `s.len` with
`sys.write`.

## Allocator (`mem.nix`)

A first-fit, free-list allocator on `mmap` (syscall 9).

* **Block header** (32 bytes, `type block`): payload size, `next`/`prev` links,
  `is_free`, magic number. 32 bytes keeps payloads 16-byte aligned.
* **Small requests** (< 128 KiB) are served from 1 MiB chunks. `alloc` walks the
  global block list for the first free block that fits and splits it if the
  remainder can hold a header plus 16 bytes.
* **Large requests** (>= 128 KiB) get a dedicated mapping tagged `MAGIC_LARGE`
  and are returned with `munmap` on free.
* **free** marks the block free and coalesces with the next and previous blocks
  when they are free and physically adjacent. A bad magic number or a block
  that is already free calls `sys.panic`.
* **realloc** returns the same pointer if the block is big enough, otherwise it
  allocates, copies and frees.
* **Limitations:** global state without locks, O(blocks) search, chunks are
  never returned to the OS.

## Arena

A linked list of `arena_chunk`s obtained from `alloc`. Allocation bumps `used`
in the head chunk (16-byte aligned); when it does not fit, a new chunk of
`max(chunk_size, n)` is pushed. `arena_reset` and `arena_free` release every
chunk. The compiler's `region` statement calls `arena_new` / `arena_free`.

## sys

`write` loops until all bytes are written, `panic` writes to fd 2 and sends
SIGABRT (`kill(getpid(), 6)`), `time_ns` uses `clock_gettime(CLOCK_MONOTONIC)`.
`sys` is self-contained so that the other modules can use it for errors without
import cycles.

## System call numbers used

`read` 0, `write` 1, `mmap` 9, `munmap` 11, `getpid` 39, `kill` 62,
`clock_gettime` 228, `exit_group` 231.
