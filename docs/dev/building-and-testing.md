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
| `tests/test_editor.py` | Headless editor tests (`python3 -m unittest tests.test_editor`) |

### Adding a test

1. Write `tests/cases/foo.nix` (put helper modules in a subdirectory such as
   `tests/cases/lib/`; the runner only compiles top-level files).
2. Build and run it, check the output by hand, save it as `tests/cases/foo.out`.
3. For a diagnostic test, create `tests/errors/foo.nix` with the `-- expect-error:` line.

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
