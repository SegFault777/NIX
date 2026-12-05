#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
# Run the NIX regression suite:
#   tests/cases/*.nix   compiled, run, stdout compared with the .out file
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
    if python3 bin/nixc "$src" -o "$tmp/err" 2> "$tmp/err.txt"; then
        bad "error/$name (compiled but should fail)"
    elif grep -qF -- "$want" "$tmp/err.txt"; then
        ok "error/$name"
    else
        bad "error/$name (got: $(head -1 "$tmp/err.txt"))"
    fi
done

if python3 tests/fuzz_expr.py 40 > "$tmp/fuzz.txt" 2>&1; then ok "fuzz (40 random programs vs. semantic model)"; else bad "fuzz"; cat "$tmp/fuzz.txt"; fi

if python3 -m unittest tests.test_editor > "$tmp/ed.txt" 2>&1; then ok "editor"; else bad "editor"; cat "$tmp/ed.txt"; fi

echo "$pass passed, $fail failed"
[ "$fail" -eq 0 ]
