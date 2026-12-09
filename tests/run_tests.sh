#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
# Run the NIX regression suite:
#   tests/cases/*.nix   compiled, run, stdout compared with the .out file
#   tests/traps/*.nix   must stop with exit status 134 and the stderr text named in line 1
#   tests/compat/*.nix  edition compatibility cases (options in line 1)
#   tests/errors/*.nix  must fail to compile with the message named in line 1
#   tests/fuzz_expr.py   random integer programs checked against a semantic model
#   tests/test_editor.py headless editor tests
# Exit status is non-zero if anything fails.
cd "$(dirname "$0")/.." || exit 1
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
pass=0; fail=0
ok()  { echo "ok    $1"; pass=$((pass + 1)); }
bad() { echo "FAIL  $1"; fail=$((fail + 1)); }

for src in tests/cases/*.nix; do
    name=$(basename "$src" .nix)
    if ! python3 bin/nixc "$src" -o "$tmp/$name"; then bad "$name (compile)"; continue; fi
    if "$tmp/$name" > "$tmp/$name.actual" 2>&1 && diff -u "tests/cases/$name.out" "$tmp/$name.actual" > /dev/null; then
        ok "$name"
    else
        bad "$name (output)"
    fi
done

for src in tests/errors/*.nix; do
    name=$(basename "$src" .nix)
    want=$(sed -n '1s/^-- expect-error: //p' "$src")
    args=$(sed -n '2s/^-- nixc-args: //p' "$src")
    if python3 bin/nixc $args "$src" -o "$tmp/err" 2> "$tmp/err.txt"; then
        bad "error/$name (compiled but should fail)"
    elif grep -qF -- "$want" "$tmp/err.txt"; then
        ok "error/$name"
    else
        bad "error/$name (got: $(head -1 "$tmp/err.txt"))"
    fi
done

# Programs written for edition 2612c must keep their meaning (specification freeze).
for name in allocator arena fizzbuzz hello multi pointers semantics syscall enum_match defer_loop fnptr struct_values misc_features regalloc; do
    if ! python3 bin/nixc --edition 2612c "tests/cases/$name.nix" -o "$tmp/c_$name"; then bad "edition-2612c/$name (compile)"; continue; fi
    if "$tmp/c_$name" > "$tmp/c_$name.actual" 2>&1 && diff -u "tests/cases/$name.out" "$tmp/c_$name.actual" > /dev/null; then
        ok "edition-2612c/$name"
    else
        bad "edition-2612c/$name (output)"
    fi
done

# ... and programs written for edition 2612d must keep their meaning under 2612e.
for name in allocator arena fizzbuzz hello multi pointers semantics syscall enum_match defer_loop fnptr struct_values misc_features regalloc generics slices edition_2612d range_max; do
    if ! python3 bin/nixc --edition 2612d -I tests/cases/lib "tests/cases/$name.nix" -o "$tmp/d_$name"; then bad "edition-2612d/$name (compile)"; continue; fi
    if "$tmp/d_$name" > "$tmp/d_$name.actual" 2>&1 && diff -u "tests/cases/$name.out" "$tmp/d_$name.actual" > /dev/null; then
        ok "edition-2612d/$name"
    else
        bad "edition-2612d/$name (output)"
    fi
done

for src in tests/compat/*.nix; do
    name=$(basename "$src" .nix)
    args=$(sed -n '1s/^-- nixc-args: //p' "$src")
    if python3 bin/nixc $args "$src" -o "$tmp/cp_$name" && "$tmp/cp_$name" > "$tmp/cp_$name.actual" 2>&1 \
        && diff -u "tests/compat/$name.out" "$tmp/cp_$name.actual" > /dev/null; then ok "compat/$name"; else bad "compat/$name"; fi
done

for src in tests/traps/*.nix; do
    name=$(basename "$src" .nix)
    want=$(sed -n '1s/^-- expect-trap: //p' "$src")
    if ! python3 bin/nixc "$src" -o "$tmp/trap_$name"; then bad "trap/$name (compile)"; continue; fi
    "$tmp/trap_$name" > /dev/null 2> "$tmp/trap.txt"; rc=$?
    if [ "$rc" -eq 134 ] && grep -qF -- "$want" "$tmp/trap.txt"; then ok "trap/$name"; else bad "trap/$name (rc=$rc)"; fi
done

if python3 tests/fuzz_expr.py 40 > "$tmp/fuzz.txt" 2>&1; then ok "fuzz (40 random programs vs. semantic model)"; else bad "fuzz"; cat "$tmp/fuzz.txt"; fi

if python3 -m unittest tests.test_editor > "$tmp/ed.txt" 2>&1; then ok "editor"; else bad "editor"; cat "$tmp/ed.txt"; fi

echo "$pass passed, $fail failed"
[ "$fail" -eq 0 ]
