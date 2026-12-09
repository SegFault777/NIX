# The `nix` project tool

`nix` builds, tests, formats and packages NIX projects and manages their
dependencies. It needs only Python.

```sh
python3 bin/nix new hello          # create ./hello with nix.toml, src/, tests/
cd hello
python3 bin/nix run                # build and run
python3 bin/nix test               # run tests/*.nix
python3 bin/nix fmt                # format sources
```

On Windows use `bin\\nix.ps1` or `bin\\nix.cmd`. `nix --version` prints the NIX
version (`NIX-2612d`). `-C DIR` runs as if started in `DIR`.

## Project layout

```
nix.toml        manifest
nix.lock        resolved dependencies (checksums), written by the tool
src/main.nix    entry point of a program   (src/lib.nix for a library)
src/*.nix       further modules
tests/*.nix     test programs with optional .out files
target/         build output (git-ignored)
```

## The manifest `nix.toml`

```toml
[package]
name = "hello"            # lowercase letters, digits, underscores
version = "0.1.0"         # semantic version
edition = "2612d"         # language edition used to compile this package
target = "x86_64-unknown-linux-gnu"   # optional default target (see targets.md)
description = ""
license = "GPL-3.0-or-later"

[dependencies]
util = "^1.2"                                   # from the registry
local = { path = "../local", version = "0.3" }  # from a directory

[dev-dependencies]
```

## Commands

| Command | Meaning |
|---------|---------|
| `new NAME [--lib]` / `init [NAME]` | Create a project in a new / the current directory |
| `build [--bin B] [--asm] [-v] [--locked] [--target T]` | Compile into `target/bin/` (`target/<triple>/bin/` for other targets) |
| `check` | Type-check only |
| `run [--bin B] [-- args]` | Build and run |
| `test [FILTER] [--update] [--locked]` | Run `tests/*.nix` and compare with `.out`; `--update` rewrites `.out` |
| `clean` | Remove `target/` |
| `fmt [--check] [--diff] [paths]` | Format sources, see below |
| `add NAME[@REQ] [--path DIR] [--dev]` / `remove NAME` | Edit dependencies |
| `update [NAMES]` | Re-resolve to the newest allowed versions |
| `tree` | Show the dependency tree |
| `package` / `publish` / `search [Q]` / `info` | Package, publish, list, show |

A test passes when the program exits with status 0 and its standard output
equals `tests/<name>.out` (if that file exists).

## Dependencies and the registry

* Requirements are `"^1.2"`-style version ranges or `{ path = ... }`.
* The resolver picks the highest version matching all requirements. A version
  recorded in `nix.lock` is kept unless you run `nix update`; `--locked` makes
  the build fail if the lock file would change.
* A **registry** is a directory (or a `file://` / `http(s)` URL) containing
  `<name>/index.json` and `<name>-<version>.nixpkg` (a deterministic gzip tar
  with a sha256 checksum). Set it with `--registry` or `$NIX_REGISTRY`
  (default `~/.nix/registry`); downloads are cached in `$NIX_CACHE`.
* Publishing to **remote** registries is not implemented yet; `publish` writes
  to a directory registry.
* The `edition` of each package is passed to the compiler, so a 2612c library
  keeps compiling as 2612c inside a 2612d program.

## `nix fmt`

`nix fmt` rewrites `.nix` files into one fixed layout: 4 spaces per block
level (`elif`, `else`, `when`, `end` line up with their construct), one space
around binary operators and none around `..`, `.` or inside brackets, two
spaces before an end-of-line `--` comment, at most one blank line in a row,
consecutive `use` lines sorted, and exactly one newline at the end. It
**preserves the token stream** (only whitespace, layout and the order of
consecutive `use` lines change), is idempotent, and refuses files that do not
parse. `--check` exits with status 1
if a file would change (for CI); `--diff` prints the changes. `-` formats
standard input to standard output. Default paths: `src tests examples`.
The same formatter is available in the editor with **Ctrl-F**.
