# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Headless tests for nixedit: buffer logic and scripted editor sessions."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "compiler"))

from nixedit.buffer import Buffer          # noqa: E402
from nixedit.editor import Editor          # noqa: E402
from nixedit.term import FakeTerminal      # noqa: E402


def typed(text):
    return ["enter" if c == "\n" else c for c in text]


class BufferTests(unittest.TestCase):
    def test_insert_backspace_undo(self):
        b = Buffer()
        b.insert("hello")
        b.newline()
        b.insert("x")
        b.backspace()
        b.backspace()
        self.assertEqual(b.text, "hello")
        self.assertTrue(b.undo())
        self.assertEqual(b.text, "hello\n")

    def test_auto_indent_and_dedent(self):
        b = Buffer()
        b.insert("proc main() is\n")
        self.assertEqual(b.col, 4)
        b.insert("end")
        self.assertEqual(b.line, "end")

    def test_movement_clamps(self):
        b = Buffer("ab\ncdef")
        b.down()
        b.end()
        b.up()
        self.assertEqual((b.row, b.col), (0, 2))


class EditorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "prog.nix")

    def tearDown(self):
        self.tmp.cleanup()

    def session(self, keys):
        term = FakeTerminal(keys)
        ed = Editor(term, self.path)
        ed.run()
        return ed

    def test_write_build_run(self):
        src = 'use ix.io\nproc main() -> i32 is\nio.println("from nixedit")\nreturn 0\nend\n'
        keys = typed(src) + ["ctrl-r", "ctrl-q"]
        ed = self.session(keys)
        self.assertTrue(Path(self.path).exists())
        self.assertIn("from nixedit", ed.output)
        self.assertIn("-- exit code 0", ed.output)

    def test_error_jumps_to_line(self):
        keys = typed("proc main() -> i32 is\nreturn nope\nend") + ["ctrl-b", "ctrl-q"]
        ed = self.session(keys)
        self.assertEqual(ed.error_line, 2)
        self.assertEqual(ed.buf.row, 1)
        self.assertIn("unknown name 'nope'", ed.output[0])

    def test_command_line_and_shell(self):
        keys = ["ctrl-e"] + typed("!echo hi") + ["enter", "ctrl-q"]
        ed = self.session(keys)
        self.assertEqual(ed.output[0], "hi")

    def test_quit_needs_confirmation(self):
        ed = self.session(["a", "ctrl-q", "b", "ctrl-q", "ctrl-q"])
        self.assertFalse(ed.running)

    def test_format_key_and_command(self):
        Path(self.path).write_text("proc main()->i32 is\nreturn  0\nend\n")
        ed = self.session(["ctrl-f", "ctrl-s", "ctrl-q"])
        self.assertEqual(Path(self.path).read_text(), "proc main() -> i32 is\n    return 0\nend\n")
        ed = self.session(["ctrl-e"] + typed("fmt") + ["enter", "ctrl-q"])
        self.assertEqual(ed.message, "already formatted")

    def test_build_inside_a_project(self):
        from nixpkg import scaffold
        proj = Path(self.tmp.name) / "proj"
        scaffold.create(proj, "proj")
        self.path = str(proj / "src" / "main.nix")
        ed = self.session(["ctrl-r", "ctrl-q"])
        self.assertTrue((proj / "target" / "bin" / "proj").is_file())
        self.assertIn("Hello from proj!", ed.output)

    def test_render_has_status(self):
        term = FakeTerminal([])
        ed = Editor(term, self.path)
        ed.render()
        self.assertIn("Ln 1, Col 1", term.frame)


if __name__ == "__main__":
    unittest.main()
