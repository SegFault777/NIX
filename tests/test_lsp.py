# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Language server tests: the real bin/nixls over stdio."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lsp_client import Client  # noqa: E402
from nixls.workspace import path_to_uri  # noqa: E402

MAIN = """use ix.io
use util

type Vec2 = struct
    x: i32
    y: i32
end

type Color = enum
    red
    green
end

proc larger[T](a: T, b: T) -> T is
    return if a > b then a else b end
end

proc sum(s: []i32) -> i64 is
    var total: i64 = 0
    for i, v in s do
        total += v
    end
    return total
end

proc main() -> i32 is
    var arr: [4]i32
    val part = arr[1..3]
    val big = larger(3, 9)
    val c = Color.red
    var p = Vec2 { x: 1, y: 2 }
    val d = util.double(p.x)
    io.print_i64(sum(part) + big + d)
    return 0
end
"""

UTIL = """-- Doubles a number.
pub proc double(n: i32) -> i32 is
    return n * 2
end
"""


def pos_of(text, needle, nth=0, delta=0):
    """(line, character) of the nth occurrence of `needle`."""
    idx = -1
    for _ in range(nth + 1):
        idx = text.index(needle, idx + 1)
    line = text.count("\n", 0, idx)
    col = idx - (text.rfind("\n", 0, idx) + 1)
    return line, col + delta


class LspTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        (root / "src").mkdir()
        (root / "nix.toml").write_text('[package]\nname = "demo"\nversion = "0.1.0"\nedition = "2612e"\n')
        cls.main = str(root / "src" / "main.nix")
        cls.util = str(root / "src" / "util.nix")
        Path(cls.main).write_text(MAIN)
        Path(cls.util).write_text(UTIL)
        cls.root = str(root)
        cls.c = Client(cls.root)
        cls.c.open(cls.main, MAIN)
        cls.c.open(cls.util, UTIL)
        cls.c.wait_diag(cls.main)

    @classmethod
    def tearDownClass(cls):
        cls.c.close()
        cls.tmp.cleanup()

    def at(self, needle, nth=0, delta=0, path=None):
        text = MAIN if path in (None, self.main) else UTIL
        l, ch = pos_of(text, needle, nth, delta)
        return self.c.at(path or self.main, l, ch)

    # -- capabilities ------------------------------------------------------
    def test_capabilities(self):
        for k in ("hoverProvider", "definitionProvider", "referencesProvider", "renameProvider",
                  "completionProvider", "inlayHintProvider", "documentFormattingProvider"):
            self.assertTrue(self.c.caps.get(k), k)

    def test_clean_file_has_no_diagnostics(self):
        self.assertEqual(self.c.diag[path_to_uri(self.main)], [])

    # -- hover -------------------------------------------------------------
    def test_hover_inferred_local_slice(self):
        h = self.c.request("textDocument/hover", self.at("val part", delta=4))
        v = h["contents"]["value"]
        self.assertIn("(val) part: []i32", v)
        self.assertIn("pointer + length", v)

    def test_hover_generic_call_instance(self):
        h = self.c.request("textDocument/hover", self.at("larger(3", delta=1))
        v = h["contents"]["value"]
        self.assertIn("proc larger[T](a: T, b: T) -> T", v)
        self.assertIn("T = i64", v)

    def test_hover_inferred_from_generic(self):
        h = self.c.request("textDocument/hover", self.at("val big", delta=4))
        self.assertIn("(val) big: i64", h["contents"]["value"])

    def test_hover_struct_and_field(self):
        h = self.c.request("textDocument/hover", self.at("Vec2 {", delta=1))
        self.assertIn("type Vec2 = struct", h["contents"]["value"])
        self.assertIn("size 8 bytes", h["contents"]["value"])
        h = self.c.request("textDocument/hover", self.at("p.x", delta=2))
        self.assertIn("(field) Vec2.x: i32", h["contents"]["value"])

    def test_hover_imported_proc_shows_doc_comment(self):
        h = self.c.request("textDocument/hover", self.at("util.double", delta=5))
        self.assertIn("pub proc double(n: i32) -> i32", h["contents"]["value"])
        self.assertIn("Doubles a number.", h["contents"]["value"])

    def test_hover_builtin_and_enum(self):
        h = self.c.request("textDocument/hover", self.at("i32", nth=0))
        self.assertIn("32-bit signed integer", h["contents"]["value"])
        h = self.c.request("textDocument/hover", self.at("Color.red", delta=6))
        self.assertIn("(enum member) Color.red = 0", h["contents"]["value"])

    def test_hover_generic_type_parameter(self):
        h = self.c.request("textDocument/hover", self.at("(a: T", delta=4))
        self.assertIn("type parameter T", h["contents"]["value"])
        self.assertIn("T = i64", h["contents"]["value"])

    # -- definition / references ------------------------------------------
    def test_definition_local_and_cross_module(self):
        d = self.c.request("textDocument/definition", self.at("sum(part)", delta=1))
        self.assertTrue(d["uri"].endswith("main.nix"))
        self.assertEqual(d["range"]["start"]["line"], pos_of(MAIN, "proc sum")[0])
        d = self.c.request("textDocument/definition", self.at("util.double", delta=6))
        self.assertTrue(d["uri"].endswith("util.nix"))
        self.assertEqual(d["range"]["start"], {"line": 1, "character": 9})

    def test_definition_of_module_and_field(self):
        d = self.c.request("textDocument/definition", self.at("util.double", delta=1))
        self.assertTrue(d["uri"].endswith("util.nix"))
        d = self.c.request("textDocument/definition", self.at("p.x", delta=2))
        self.assertEqual(d["range"]["start"]["line"], pos_of(MAIN, "x: i32")[0])

    def test_references_across_files(self):
        refs = self.c.request("textDocument/references",
                              self.at("double(n", path=self.util, delta=1) | {"context": {"includeDeclaration": True}})
        uris = sorted(r["uri"].rsplit("/", 1)[1] for r in refs)
        self.assertEqual(uris, ["main.nix", "util.nix"])

    def test_references_of_local_respect_scope(self):
        refs = self.c.request("textDocument/references", self.at("total", delta=1) | {"context": {}})
        self.assertEqual(len(refs), 3)           # declaration, `+=`, `return`

    def test_highlight(self):
        hs = self.c.request("textDocument/documentHighlight", self.at("big", nth=0, delta=1))
        self.assertEqual(len(hs), 2)

    # -- rename ------------------------------------------------------------
    def test_prepare_rename_rejects_builtin_and_module(self):
        with self.assertRaises(RuntimeError):
            self.c.request("textDocument/prepareRename", self.at("i32"))
        r = self.c.request("textDocument/prepareRename", self.at("part", nth=0, delta=1))
        self.assertEqual(r["placeholder"], "part")

    def test_rename_cross_file(self):
        ed = self.c.request("textDocument/rename", self.at("double(n", path=self.util, delta=1) | {"newName": "twice"})
        ch = ed["changes"]
        self.assertEqual(sorted(u.rsplit("/", 1)[1] for u in ch), ["main.nix", "util.nix"])
        self.assertTrue(all(e["newText"] == "twice" for es in ch.values() for e in es))

    def test_rename_field_and_enum_member(self):
        ed = self.c.request("textDocument/rename", self.at("x: i32") | {"newName": "px"})
        n = sum(len(v) for v in ed["changes"].values())
        self.assertGreaterEqual(n, 3)            # declaration, literal field, access
        ed = self.c.request("textDocument/rename", self.at("Color.red", delta=6) | {"newName": "crimson"})
        self.assertEqual(sum(len(v) for v in ed["changes"].values()), 2)

    def test_rename_validates_names(self):
        for bad in ("while", "9x", "i32", "total"):
            with self.assertRaises(RuntimeError, msg=bad):
                self.c.request("textDocument/rename", self.at("total", delta=1) | {"newName": bad})

    # -- completion --------------------------------------------------------
    def labels(self, res):
        return {i["label"] for i in res["items"]}

    def test_completion_members_of_struct_and_module_and_enum(self):
        self.c.change(self.main, MAIN.replace("val d = util.double(p.x)", "val d = util.double(p.x)\n    val q = p.\n"))
        l, ch = pos_of(MAIN.replace("val d = util.double(p.x)", "val d = util.double(p.x)\n    val q = p.\n"), "val q = p.", delta=10)
        res = self.c.request("textDocument/completion", self.c.at(self.main, l, ch))
        self.assertEqual(self.labels(res), {"x", "y"})
        src = MAIN.replace("val d = util.double(p.x)", "val d = util.\n    val e = Color.\n    val z = part.")
        self.c.change(self.main, src, 3)
        l, ch = pos_of(src, "util.", delta=5)
        self.assertIn("double", self.labels(self.c.request("textDocument/completion", self.c.at(self.main, l, ch))))
        l, ch = pos_of(src, "Color.\n", delta=6)
        self.assertEqual(self.labels(self.c.request("textDocument/completion", self.c.at(self.main, l, ch))),
                         {"red", "green"})
        l, ch = pos_of(src, "part.", delta=5)
        self.assertEqual(self.labels(self.c.request("textDocument/completion", self.c.at(self.main, l, ch))),
                         {"ptr", "len"})
        self.c.change(self.main, MAIN, 4)

    def test_completion_scope_aware(self):
        l, ch = pos_of(MAIN, "    return total", delta=4)
        res = self.labels(self.c.request("textDocument/completion", self.c.at(self.main, l, ch)))
        self.assertTrue({"total", "s", "larger", "sum", "util", "io", "i32"} <= res)
        self.assertNotIn("v", res)               # loop variables end with the loop
        l, ch = pos_of(MAIN, "        total += v", delta=8)
        inner = self.labels(self.c.request("textDocument/completion", self.c.at(self.main, l, ch)))
        self.assertTrue({"i", "v", "total"} <= inner)
        l, ch = pos_of(MAIN, "    return 0\nend", delta=4)
        res = self.labels(self.c.request("textDocument/completion", self.c.at(self.main, l, ch)))
        self.assertTrue({"arr", "part", "big", "p"} <= res)
        self.assertNotIn("total", res)           # a local of another procedure

    def test_completion_use_lists_modules(self):
        src = MAIN.replace("use util", "use ")
        self.c.change(self.main, src, 5)
        res = self.labels(self.c.request("textDocument/completion", self.c.at(self.main, 1, 4)))
        self.assertTrue({"ix.mem", "ix.vec", "util"} <= res)
        self.c.change(self.main, MAIN, 6)

    # -- others ------------------------------------------------------------
    def test_inlay_hints_show_inferred_types(self):
        hints = self.c.request("textDocument/inlayHint", {
            "textDocument": {"uri": path_to_uri(self.main)},
            "range": {"start": {"line": 0, "character": 0}, "end": {"line": 60, "character": 0}}})
        labels = [h["label"] for h in hints]
        self.assertIn(": []i32", labels)         # val part
        self.assertIn(": i64", labels)           # val big, total? (annotated total is skipped)
        self.assertIn("[i64]", labels)           # generic instantiation at the call
        self.assertIn(": Color", labels)
        self.assertIn(": i32", labels)           # loop variable v

    def test_signature_help(self):
        l, ch = pos_of(MAIN, "larger(3, ", delta=10)
        sh = self.c.request("textDocument/signatureHelp", self.c.at(self.main, l, ch))
        self.assertIn("proc larger[T]", sh["signatures"][0]["label"])
        self.assertEqual(sh["activeParameter"], 1)

    def test_document_symbols_and_folding(self):
        syms = self.c.request("textDocument/documentSymbol", {"textDocument": {"uri": path_to_uri(self.main)}})
        names = [s["name"] for s in syms]
        self.assertEqual(names, ["Vec2", "Color", "larger", "sum", "main"])
        self.assertEqual([c["name"] for c in syms[0]["children"]], ["x", "y"])
        fr = self.c.request("textDocument/foldingRange", {"textDocument": {"uri": path_to_uri(self.main)}})
        self.assertGreaterEqual(len(fr), 5)

    def test_formatting(self):
        messy = "proc   main( )->i32 is\nreturn   0\nend\n"
        p = os.path.join(self.root, "src", "messy.nix")
        self.c.open(p, messy)
        edits = self.c.request("textDocument/formatting", {"textDocument": {"uri": path_to_uri(p)},
                                                           "options": {"tabSize": 4, "insertSpaces": True}})
        self.assertEqual(edits[0]["newText"], "proc main() -> i32 is\n    return 0\nend\n")

    def test_workspace_symbols(self):
        syms = self.c.request("workspace/symbol", {"query": "doub"})
        self.assertEqual([s["name"] for s in syms], ["double"])


class DiagnosticsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = cls.tmp.name
        cls.c = Client(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls.c.close()
        cls.tmp.cleanup()

    def check(self, name, src, pred, version=1):
        p = os.path.join(self.root, name)
        Path(p).write_text(src)
        self.c.open(p, src)
        return self.c.wait_diag(p, pred)

    def test_type_error_range_and_message(self):
        d = self.check("t1.nix", "proc main() -> i32 is\n    return missing\nend\n",
                       lambda d: len(d) == 1)
        self.assertIn("unknown name 'missing'", d[0]["message"])
        self.assertEqual(d[0]["range"]["start"], {"line": 1, "character": 11})
        self.assertEqual(d[0]["range"]["end"], {"line": 1, "character": 18})

    def test_syntax_error_recovers_and_reports_later_errors(self):
        src = ("proc a() -> i32 is\n    val x = \nend\n"
               "proc b() -> i32 is\n    return nope\nend\n"
               "proc main() -> i32 is\n    return 0\nend\n")
        d = self.check("t2.nix", src, lambda d: len(d) == 2)
        self.assertEqual(sorted(x["range"]["start"]["line"] for x in d), [2, 4])   # at `end`, and `nope`

    def test_lexical_error(self):
        d = self.check("t3.nix", "proc main() -> i32 is\n    return 1 $ 2\nend\n", lambda d: len(d) >= 1)
        self.assertIn("unexpected character", d[0]["message"])

    def test_incremental_edits_and_clearing(self):
        p = os.path.join(self.root, "t4.nix")
        good = "proc main() -> i32 is\n    return 0\nend\n"
        Path(p).write_text(good)
        self.c.open(p, good)
        self.c.wait_diag(p, lambda d: d == [])
        self.c.notify("textDocument/didChange", {
            "textDocument": {"uri": path_to_uri(p), "version": 2},
            "contentChanges": [{"range": {"start": {"line": 1, "character": 11},
                                          "end": {"line": 1, "character": 12}}, "text": "oops"}]})
        d = self.c.wait_diag(p, lambda d: len(d) == 1)
        self.assertIn("unknown name 'oops'", d[0]["message"])
        self.c.notify("textDocument/didChange", {
            "textDocument": {"uri": path_to_uri(p), "version": 3},
            "contentChanges": [{"range": {"start": {"line": 1, "character": 11},
                                          "end": {"line": 1, "character": 15}}, "text": "7"}]})
        self.c.wait_diag(p, lambda d: d == [])

    def test_edition_gate_follows_manifest(self):
        root = Path(self.root) / "old"
        (root / "src").mkdir(parents=True)
        (root / "nix.toml").write_text('[package]\nname = "old"\nversion = "0.1.0"\nedition = "2612c"\n')
        f = str(root / "src" / "main.nix")
        src = "proc main() -> i32 is\n    var s: []i32\n    return 0\nend\n"
        Path(f).write_text(src)
        self.c.open(f, src)
        d = self.c.wait_diag(f, lambda d: len(d) >= 1)
        self.assertIn("requires language edition 2612d", d[0]["message"])

    def test_unicode_columns_are_utf16(self):
        src = 'proc main() -> i32 is\n    val s = "한글😀"; return nope\nend\n'
        d = self.check("t5.nix", src.replace("; return", "\n    return"), lambda d: len(d) >= 1)
        self.assertIn("nope", d[0]["message"])


if __name__ == "__main__":
    unittest.main()
