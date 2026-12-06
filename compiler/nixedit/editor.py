# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""The nixedit editor: screen rendering, key handling and commands."""
import sys
from pathlib import Path

from nixc.version import NIX_VERSION

from . import actions, highlight
from .buffer import Buffer
from .term import open_terminal

HELP = [
    "NIX editor " + NIX_VERSION,
    "Ctrl-S save   Ctrl-Q quit   Ctrl-Z undo   Ctrl-O show/hide output",
    "Ctrl-B / F5  build          Ctrl-R / F6  build and run",
    "Ctrl-F       format the file (like `nix fmt`)",
    "Ctrl-E       command line:  build  run  asm  fmt  save [f]  open f  new  help  quit  !<shell cmd>",
    "Inside a project (nix.toml) F5 / F6 build the whole project like `nix build`.",
    "Arrows, Home, End, PgUp, PgDn move; Tab inserts 4 spaces.",
]


class Editor:
    def __init__(self, term, path=None):
        self.term = term
        self.path = path
        self.buf = Buffer.load(path) if path and Path(path).exists() else Buffer()
        self.top = self.left = 0
        self.message = "Ctrl-E for commands, F1 for help"
        self.output = list(HELP)
        self.show_output = True
        self.quit_armed = False
        self.running = True
        self.exe = None
        self.error_line = None

    # ---- rendering -----------------------------------------------------
    def layout(self):
        w, h = self.term.size()
        pane = min(8, max(0, h - 6)) if self.show_output and self.output else 0
        return w, h, pane, h - 2 - pane - (1 if pane else 0)

    def render(self):
        w, h, pane, rows = self.layout()
        gutter = len(str(len(self.buf.lines))) + 1
        textw = max(1, w - gutter)
        b = self.buf
        if b.row < self.top:
            self.top = b.row
        if b.row >= self.top + rows:
            self.top = b.row - rows + 1
        if b.col < self.left:
            self.left = b.col
        if b.col >= self.left + textw:
            self.left = b.col - textw + 1
        name = self.path or "[untitled]"
        out = ["\x1b[?25l\x1b[H",
               f"\x1b[7m {name}{' *' if b.dirty else ''}".ljust(w - 12)[:w - 12]
               + f"{NIX_VERSION} \x1b[0m".rjust(12 + 4) + "\x1b[K\r\n"]
        for r in range(self.top, self.top + rows):
            if r < len(b.lines):
                num = f"\x1b[90m{r + 1:>{gutter - 1}} \x1b[0m"
                mark = "\x1b[41m" if self.error_line == r + 1 else ""
                out.append(num + mark + highlight.render(b.lines[r], self.left, textw)
                           + "\x1b[0m\x1b[K\r\n")
            else:
                out.append("\x1b[90m~\x1b[0m\x1b[K\r\n")
        if pane:
            out.append("\x1b[7m" + " output ".ljust(w) + "\x1b[0m\r\n")
            for line in self.output[-pane:]:
                out.append(line[:w] + "\x1b[K\r\n")
            out.append("\x1b[J" if len(self.output) >= pane else "")
            for _ in range(pane - min(pane, len(self.output))):
                out.append("\x1b[K\r\n")
        status = f" {self.message}"
        out.append("\x1b[7m" + status.ljust(w - 14)[:w - 14]
                   + f"Ln {b.row + 1}, Col {b.col + 1} ".rjust(14) + "\x1b[0m")
        out.append(f"\x1b[{b.row - self.top + 2};{b.col - self.left + gutter + 1}H\x1b[?25h")
        self.term.write("".join(out))

    # ---- input ---------------------------------------------------------
    def prompt(self, label):
        text = ""
        while True:
            self.message = f"{label}{text}"
            self.render()
            k = self.term.read_key()
            if k == "enter":
                return text
            if k in ("esc", "ctrl-q", "ctrl-c"):
                return None
            if k == "backspace":
                text = text[:-1]
            elif len(k) == 1:
                text += k

    def handle(self, k):
        b = self.buf
        if k != "ctrl-q":
            self.quit_armed = False
        if len(k) == 1:
            b.insert(k)
        elif k == "enter":
            b.newline()
        elif k == "tab":
            b.tab()
        elif k == "backspace":
            b.backspace()
        elif k == "delete":
            b.delete()
        elif k in ("left", "right", "home", "end"):
            getattr(b, k)()
        elif k == "up":
            b.up()
        elif k == "down":
            b.down()
        elif k == "pgup":
            b.up(self.layout()[3] - 1)
        elif k == "pgdn":
            b.down(self.layout()[3] - 1)
        elif k == "ctrl-s":
            self.save()
        elif k == "ctrl-q":
            self.quit()
        elif k == "ctrl-z":
            self.message = "undone" if b.undo() else "nothing to undo"
        elif k in ("ctrl-b", "f5"):
            self.build()
        elif k in ("ctrl-r", "f6"):
            self.build(run=True)
        elif k == "ctrl-f":
            self.format()
        elif k == "ctrl-o":
            self.show_output = not self.show_output
        elif k == "ctrl-e":
            cmd = self.prompt(": ")
            self.message = ""
            if cmd:
                self.command(cmd)
        elif k == "f1":
            self.output, self.show_output = list(HELP), True

    # ---- commands ------------------------------------------------------
    def save(self, path=None):
        path = path or self.path or self.prompt("Save as: ")
        if not path:
            self.message = "save cancelled"
            return False
        self.path = path
        self.buf.save(path)
        self.message = f"saved {path}"
        return True

    def quit(self):
        if self.buf.dirty and not self.quit_armed:
            self.quit_armed = True
            self.message = "unsaved changes - press Ctrl-Q again to quit"
            return
        self.running = False

    def format(self):
        new, error = actions.format_text(self.buf.text)
        if error:
            self.message = "cannot format: " + error
            return False
        if new == self.buf.text:
            self.message = "already formatted"
            return True
        row, col = self.buf.row, self.buf.col
        self.buf.snapshot()
        self.buf.lines = new.split("\n")  # keep the trailing "" so text == new
        self.buf.goto(row, col)
        self.message = "formatted"
        return True

    def build(self, run=False):
        if not self.path or self.buf.dirty:
            if not self.save():
                return False
        root = actions.project_root(self.path)
        if root is not None:
            ok, lines, exe, err = actions.build_project(root, self.path)
        else:
            ok, lines, exe, err = actions.build(self.path)
        self.output, self.show_output = lines, True
        self.error_line = err
        if not ok:
            if err:
                self.buf.goto(err - 1)
            self.message = "build failed"
            return False
        self.exe, self.message = exe, "build ok"
        if run and exe is None:
            self.output.append("-- this project has no binary to run")
        elif run:
            self.output += actions.run(exe)
            self.message = "ran " + exe
        return True

    def command(self, text):
        text = text.strip()
        word, _, rest = text.partition(" ")
        rest = rest.strip()
        if text.startswith("!"):
            self.output = actions.shell_command(text[1:], str(Path(self.path).parent) if self.path else None)
            self.show_output = True
        elif word == "fmt":
            self.format()
        elif word == "build":
            self.build()
        elif word == "run":
            self.build(run=True)
        elif word == "asm":
            if self.path or self.save():
                self.output, self.show_output = actions.assembly(self.path), True
        elif word == "save":
            self.save(rest or None)
        elif word == "open" and rest:
            if Path(rest).exists():
                self.buf, self.path = Buffer.load(rest), rest
                self.top = self.left = 0
                self.message = "opened " + rest
            else:
                self.message = "no such file: " + rest
        elif word == "new":
            self.buf, self.path, self.top, self.left = Buffer(), None, 0, 0
        elif word == "help":
            self.output, self.show_output = list(HELP), True
        elif word in ("quit", "q"):
            self.running = False
        else:
            self.message = f"unknown command '{text}' (try 'help')"

    def run(self):
        while self.running:
            self.render()
            self.handle(self.term.read_key())


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("-h", "--help"):
        print("usage: nixedit [file.nix]\n\n" + "\n".join(HELP[1:]))
        return 0
    if argv and argv[0] == "--version":
        print(NIX_VERSION)
        return 0
    with open_terminal() as term:
        Editor(term, argv[0] if argv else None).run()
    return 0
