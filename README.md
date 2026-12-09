<p align="center">
  <img src="assets/logo/NIXWORD_B.png" alt="NIX logo" width="420">
</p>

# NIX

**NIX** is a mid-level systems programming language. It is high-level enough to
read comfortably and low-level enough to hold a raw pointer, allocate memory by
hand, and talk to the kernel. Its syntax is deliberately **unlike C and Rust**:
no semicolons, no braces, no header files, no preprocessor, keyword-closed
blocks, postfix dereference, and word operators.

Current version: **NIX-2612e** - language editions **2612c, 2612d and 2612e are frozen**
(see the [2612c specification](docs/user/language-specification.md) and the addenda
[2612d](docs/user/language-specification-2612d.md) and
[2612e](docs/user/language-specification-2612e.md))

Since NIX-2612b the compiler no longer goes through C, and since NIX-2612c it
generates **register-based** code (promoted locals, fused compare-and-branch,
addressing modes) instead of a stack machine: about 2.4x faster programs and
half-size binaries than 2612b. `nixc` generates
**x86-64 assembly**, encodes it to **machine code** itself, and writes a static
**Linux ELF** executable. There is no C compiler, assembler, linker or libc in
the toolchain - only Python 3. The standard library, **libix**, is written in NIX
on top of raw system calls.

```nix
module hello
use ix.io

proc main() -> i32 is
    io.println("Hello, NIX!")
    return 0
end
```

## Quick start

Requirements: Python 3.8+. Programs run on Linux x86-64 (on Windows, through WSL).

```sh
git clone <this repository> nix && cd nix
python3 bin/nixc examples/hello.nix -o hello
./hello                              # Hello, NIX!   (the binary is ~780 bytes)

python3 bin/nixc -S examples/hello.nix        # show the generated assembly
python3 bin/nixc --listing examples/hello.nix # address | machine code | assembly
python3 bin/nixedit examples/hello.nix        # the built-in editor
python3 bin/nix new demo && cd demo && python3 ../bin/nix run   # project tool
make test                                      # regression suite
```

On Windows (PowerShell or cmd) use `bin\nixc.ps1` / `bin\nixedit.ps1` or
`bin\nixc.cmd` / `bin\nixedit.cmd`.

## The built-in editor: `nixedit`

A small full-screen terminal editor that works in bash, zsh, PowerShell and
cmd. Write code, press **F5** to build, **F6** to build and run; compile errors
are shown in an output pane and the cursor jumps to the failing line. **Ctrl-E**
opens a command line (`build`, `run`, `asm`, `save`, `open`, `!<any shell
command>`). See [`docs/user/editor.md`](docs/user/editor.md).

## Editor support and targets

* **Language server** `bin/nixls` and a **VS Code extension** (`editors/vscode`,
  build with `python3 editors/vscode/build_vsix.py`): live errors, completion,
  go to definition, references, rename, hover and inferred/generic/slice types.
  See [`docs/user/language-server.md`](docs/user/language-server.md).
* **Targets**: `nixc --target` builds for `x86_64-unknown-none`,
  `x86_64-pc-windows-msvc`, `i386`/`i486`/`i586`/`i686` and
  `aarch64-unknown-linux-gnu` besides the default Linux x86-64.
  See [`docs/user/targets.md`](docs/user/targets.md).

## The project tool: `nix`

`nix` builds and manages whole projects: `nix new`, `build`, `run`, `test`,
`fmt`, `add` / `remove` / `update` (dependencies with a lock file), `package`
and `publish` (registry). `nix fmt` is the canonical formatter, also on
**Ctrl-F** in the editor. See [`docs/user/nix-tool.md`](docs/user/nix-tool.md).

## A taste of NIX

```nix
use ix.io
use ix.mem

type Node = struct
    value: i32
    next: ^Node          -- ^T is a pointer to T
end

proc push(head: ^Node, value: i32) -> ^Node is
    val n: ^Node = cast(^Node, mem.alloc(sizeof(Node)))
    n^.value = value     -- p^ dereferences
    n^.next = head
    return n
end

proc main() -> i32 is
    region scratch do    -- freed automatically when the block ends
        val p: ^i64 = cast(^i64, mem.arena_alloc(scratch, sizeof(i64)))
        p^ = 42
        io.print_i64(p^)
        io.putc('\n')
    end
    return 0
end
```

## Repository layout

| Path | Contents |
|------|----------|
| `compiler/nixc/` | Compiler: lexer, parser, loader, semantic analysis, x86-64 code generator, machine-code encoder, ELF writer, driver |
| `compiler/nixedit/` | The built-in editor |
| `compiler/nixfmt/` | The `nix fmt` formatter |
| `compiler/nixls/` | The language server |
| `editors/vscode/` | VS Code extension sources and the `.vsix` build script |
| `compiler/nixpkg/` | The `nix` project tool (manifest, resolver, lock file, registry, tests) |
| `libix/src/` | libix, the runtime library, written in NIX (`mem`, `str`, `io`, `math`, `sys`, `vec`, `slice`) |
| `bin/` | Launchers: `nixc`, `nixedit`, `nix`, `nixls` (+ `.ps1` and `.cmd` for Windows) |
| `examples/` | Example programs |
| `tests/` | Regression tests (`cases/`, `errors/`, `traps/`, `compat/`, fuzz, unittest suites) |
| `docs/user/` | Tutorials and references for NIX programmers |
| `docs/dev/` | Compiler, backend, libix and editor internals |
| `docs/project/` | Philosophy, versioning, roadmap, licensing, changelog |
| `assets/logo/` | Logo files and their license |

See [`docs/README.md`](docs/README.md) for the documentation index.

## Status

NIX-2612c froze the language; edition 2612d only adds to it
([freeze policy](docs/project/spec-freeze.md)). Edition 2612c has: modules with
`pub` visibility, structs (by value, literals), enums, type aliases, procedure
values, `match`, `defer`, `region`, `loop`, if-expressions, constants and
initialised globals. Edition 2612e adds `%=`, local `const`, array `.len`, `ix.target` and port
intrinsics for x86; the target list is in [`docs/user/targets.md`](docs/user/targets.md).
Edition 2612d adds **generics** (types and procedures),
**slices** with bounds-checked indexing and slicing, **unions**, **labeled
loops**, inclusive ranges and range patterns, `static` locals, `alignof` and
`use ... as`. Use `--edition 2612c` to compile as the older edition. See
[`docs/project/roadmap.md`](docs/project/roadmap.md) for what comes next.
Default target: Linux x86-64 (seven further targets, see above). Not yet in the
language: floating point (reserved).

## Licensing

* Source code, libix and documentation: **GNU GPL v3.0 or later**
  (see [`LICENSE`](LICENSE)). SPDX: `GPL-3.0-or-later`.
* The NIX logo (`assets/logo/`): **Creative Commons Attribution 4.0
  International** (CC BY 4.0), see [`assets/logo/LICENSE`](assets/logo/LICENSE).

Programs compiled with `nixc` contain code from libix, which is
GPL-3.0-or-later. See [`docs/project/licensing.md`](docs/project/licensing.md).
