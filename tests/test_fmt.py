# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Tests for the formatter: idempotence, token preservation, whitespace
independence and a golden file."""
import collections
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "compiler"))
sys.path.insert(0, str(ROOT / "tests"))

from nixc.lexer import tokenize          # noqa: E402
from nixfmt import FormatError, format_source   # noqa: E402

MESSY = '''use ix.mem
use ix.io    -- console
module   foo

type   Pair[A,B]=struct
first:A
 second :B
end
proc  main (argc:i32,argv:^^u8)->i32 is
var x:i32=-1+2*(3-4)
  if x<0 then
return   -x
elif   x==0 then
    x = 1  --trailing
else
x=2
end


match  x   do
 when 1..=3,5 then
io.println( "a" )
else
  return 0
end
val p = Pair[i32,i64]{first:1,second:2}
val a = [3]i32{1,2,3}
return a[ 0 ]+p . first
end
'''

NEAT = '''use ix.io  -- console
use ix.mem
module foo

type Pair[A, B] = struct
    first: A
    second: B
end

proc main(argc: i32, argv: ^^u8) -> i32 is
    var x: i32 = -1 + 2 * (3 - 4)
    if x < 0 then
        return -x
    elif x == 0 then
        x = 1  --trailing
    else
        x = 2
    end

    match x do
        when 1..=3, 5 then
            io.println("a")
        else
            return 0
    end
    val p = Pair[i32, i64] { first: 1, second: 2 }
    val a = [3]i32 { 1, 2, 3 }
    return a[0] + p.first
end
'''


def toks(src):
    return [(t.kind, t.text) for t in tokenize(src, "x", "2612d")][:-1]


def all_sources():
    skip = {"tests/errors"}
    for p in sorted(ROOT.rglob("*.nix")):
        rel = p.relative_to(ROOT).as_posix()
        yield rel, p.read_text(encoding="utf-8")


class GoldenTests(unittest.TestCase):
    def test_messy_becomes_neat(self):
        self.assertEqual(format_source(MESSY), NEAT)

    def test_neat_is_unchanged(self):
        self.assertEqual(format_source(NEAT), NEAT)

    def test_empty_and_blank_files(self):
        self.assertEqual(format_source(""), "")
        self.assertEqual(format_source("\n\n  \n"), "")

    def test_crlf_and_tabs(self):
        self.assertEqual(format_source("proc f() is\r\n\treturn\r\nend\r\n"),
                         "proc f() is\n    return\nend\n")

    def test_bad_character_is_reported(self):
        with self.assertRaises(FormatError):
            format_source("val x = $\n")

    def test_comments_survive(self):
        src = "-- header\nproc f() is\n  -- inside\n  return -- done\nend\n"
        self.assertEqual(format_source(src),
                         "-- header\nproc f() is\n    -- inside\n    return  -- done\nend\n")

    def test_nested_match_and_ifx(self):
        src = ("proc f(n: i32) -> i32 is\nmatch n do\nwhen 1 then\nif n > 0 then\nreturn 1\nend\n"
               "else\nreturn if n < 0 then -1 else 0 end\nend\nend\n")
        self.assertEqual(format_source(src), (
            "proc f(n: i32) -> i32 is\n    match n do\n        when 1 then\n"
            "            if n > 0 then\n                return 1\n            end\n"
            "        else\n            return if n < 0 then -1 else 0 end\n    end\nend\n"))


class RepoTests(unittest.TestCase):
    def test_idempotent_and_token_preserving(self):
        count = 0
        for rel, text in all_sources():
            try:
                once = format_source(text)
            except FormatError as e:           # intentionally broken diagnostics tests
                self.assertIn("tests/errors", rel, f"{rel}: {e}")
                continue
            self.assertEqual(format_source(once), once, f"not idempotent: {rel}")
            try:
                before = toks(text)
            except Exception:
                continue
            after = toks(once)
            self.assertEqual(collections.Counter(before), collections.Counter(after),
                             f"tokens changed: {rel}")
            count += 1
        self.assertGreater(count, 40)

    def test_repo_sources_are_formatted(self):
        """The shipped libix, examples and tests follow the canonical style."""
        bad = []
        for rel, text in all_sources():
            if rel.startswith("tests/errors"):
                continue
            if format_source(text) != text:
                bad.append(rel)
        self.assertEqual(bad, [], "run `nix fmt` on: " + ", ".join(bad))


class FuzzTests(unittest.TestCase):
    def test_whitespace_independence(self):
        """Re-spacing a program line by line must not change the formatted result."""
        import fuzz_expr
        rnd = random.Random(7)
        for seed in range(25):
            src, _ = fuzz_expr.gen_program(seed)
            canon = format_source(src)
            mangled = []
            for line in src.split("\n"):
                parts = []
                for kind, text in toks(line + "\n") if line.strip() and not line.strip().startswith("--") else []:
                    parts.append(text)
                if not parts:
                    mangled.append(line)
                    continue
                s = ""
                for a, b in zip(parts, parts[1:] + [None]):
                    s += a
                    if b is None:
                        break
                    word = (a[-1].isalnum() or a[-1] in "_'\"") and (b[0].isalnum() or b[0] in "_'\"")
                    s += " " * (rnd.randint(1, 3) if word else rnd.randint(0, 3))
                mangled.append(" " * rnd.randint(0, 6) + s + " " * rnd.randint(0, 3))
            self.assertEqual(format_source("\n".join(mangled)), canon, f"seed {seed}")


if __name__ == "__main__":
    unittest.main()
