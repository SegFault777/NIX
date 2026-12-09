# Building and testing

There is nothing to build: run `python3 bin/nixc ...` directly from a checkout.

## Tests

```sh
make test       # same as: sh tests/run_tests.sh
```

| Suite | What it checks |
|-------|----------------|
| `tests/cases/*.nix` | Compile, run, compare stdout with the `.out` file (needs Linux x86-64) |
| `tests/errors/*.nix` | Must fail to compile; the first line `-- expect-error: TEXT` names the required message |
| `tests/fuzz_expr.py` | Random integer programs vs. a Python model of the language rules (`python3 tests/fuzz_expr.py 1000` for a long run) |
| `tests/traps/*.nix` | Must compile and abort with status 134; the `-- expect-trap:` line names the stderr text |
| `tests/compat/*.nix` | Programs that must keep their meaning under `--edition 2612c` |
| `edition-2612c/*` (in `run_tests.sh`) | 14 programs compiled with `--edition 2612c` give the same output |
| `tests/test_lsp.py` | The language server over stdio (`tests/lsp_client.py`): diagnostics, hover, definition, references, rename, completion, hints |
| `tests/test_targets.py`, `tests/run_targets.py`, `tests/emu.py` | Every target runs the test cases and the fuzz oracle (qemu-user for foreign Linux targets, Unicorn for Windows and freestanding images) |
| `tests/test_editor.py`, `tests/test_fmt.py`, `tests/test_nixpkg.py` | Headless editor, formatter (idempotence, token preservation, repo is formatted) and `nix` tool integration tests: `python3 -m unittest tests.test_editor tests.test_fmt tests.test_nixpkg` |

### Adding a test

1. Write `tests/cases/foo.nix` (put helper modules in a subdirectory such as
   `tests/cases/lib/`; the runner only compiles top-level files).
2. Build and run it, check the output by hand, save it as `tests/cases/foo.out`.
3. For a diagnostic test, create `tests/errors/foo.nix` with the `-- expect-error:` line; an optional second line `-- nixc-args: --edition 2612c` passes compiler options.
4. For a run-time trap create `tests/traps/foo.nix` with `-- expect-trap:`.
5. Run `python3 bin/nix fmt examples libix tests/cases` before committing;
   `test_repo_sources_are_formatted` fails otherwise.
6. After codegen changes run the fuzz oracle with fresh seeds:
   `python3 tests/fuzz_expr.py 300 <seed>`.
7. Set `PYTHONDONTWRITEBYTECODE=1` to keep `__pycache__` out of the tree, and
   `NIX_REGISTRY` / `NIX_CACHE` to a temp dir when testing the `nix` tool.

## Inspecting output

```sh
python3 bin/nixc -S file.nix            # assembly text
python3 bin/nixc --listing file.nix     # address, bytes, assembly
objdump -D -b binary -mi386:x86-64 -M intel --adjust-vma=0x400000 \
        --start-address=0x4000b0 prog   # independent disassembly
```

## Debugging tips

* `gdb ./prog` works: the ELF has no symbols, but `starti` and `x/20i $rip`
  show the code; compare addresses with `--listing`.
* `strace ./prog` shows every system call libix makes.

## Which tests cover which part of the specification

| Specification chapter | Tests |
|-----------------------|-------|
| 1 Lexical structure | `fizzbuzz`, `semantics`, `errors/float`, `errors/reserved_word`, `errors/syntax` |
| 2 Modules, visibility | `multi`, `errors/private_member`, `errors/alias_clash`, `errors/unknown_module` |
| 3 Types | `semantics`, `enum_match`, `fnptr`, `struct_values`, `errors/type_mismatch`, `errors/enum_*`, `errors/self_struct` |
| 4 Declarations | `misc_features`, `pointers`, `errors/assign_val`, `errors/no_main` |
| 5 Statements | `defer_loop`, `enum_match` (match), `arena`, `errors/match_*`, `errors/defer_return`, `errors/loopvar_const` |
| 6 Expressions | `semantics`, `regalloc`, `misc_features`, `struct_values`, `fuzz_expr` |
| 7 Memory model | `pointers`, `allocator`, `semantics` (sizeof, layout) |
| 8 Execution | `hello`, `syscall`, `arena` (argc) |
| 2612d D3-D7 (slices, unions, generics, labels, ranges, static, alignof) | see the table in [spec 2612d, D10](../user/language-specification-2612d.md#d10-change-list-and-compatibility) |
