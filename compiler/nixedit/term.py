# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Terminal back ends: Unix (termios) and Windows (msvcrt + VT sequences),
plus a scripted fake used by the tests."""
import os
import shutil
import sys


class FakeTerminal:
    """Feeds a scripted list of keys and records the last frame."""

    def __init__(self, keys, width=80, height=24):
        self.keys, self.width, self.height = list(keys), width, height
        self.frame = ""

    def size(self):
        return self.width, self.height

    def write(self, s):
        self.frame = s

    def read_key(self):
        return self.keys.pop(0) if self.keys else "ctrl-q"

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _name(code):
    if code == 13 or code == 10:
        return "enter"
    if code == 9:
        return "tab"
    if code in (8, 127):
        return "backspace"
    if code == 27:
        return "esc"
    if 1 <= code <= 26:
        return "ctrl-" + chr(96 + code)
    return None


class UnixTerminal:
    CSI = {"A": "up", "B": "down", "C": "right", "D": "left", "H": "home", "F": "end",
           "1~": "home", "4~": "end", "7~": "home", "8~": "end", "3~": "delete",
           "5~": "pgup", "6~": "pgdn", "15~": "f5", "17~": "f6", "11~": "f1"}

    def __enter__(self):
        import termios
        import tty
        self.fd = sys.stdin.fileno()
        self.saved = termios.tcgetattr(self.fd)
        tty.setraw(self.fd)
        sys.stdout.write("\x1b[?1049h")
        sys.stdout.flush()
        return self

    def __exit__(self, *a):
        import termios
        sys.stdout.write("\x1b[?1049l")
        sys.stdout.flush()
        termios.tcsetattr(self.fd, termios.TCSADRAIN, self.saved)
        return False

    def size(self):
        s = shutil.get_terminal_size((80, 24))
        return s.columns, s.lines

    def write(self, s):
        sys.stdout.write(s)
        sys.stdout.flush()

    def _byte(self, timeout=None):
        import select
        if timeout is not None and not select.select([self.fd], [], [], timeout)[0]:
            return None
        b = os.read(self.fd, 1)
        return b[0] if b else None

    def read_key(self):
        c = self._byte()
        if c is None:
            return "ctrl-q"
        if c == 27:
            n = self._byte(0.05)
            if n is None:
                return "esc"
            if n == ord("O"):
                k = self._byte(0.05)
                return {ord("P"): "f1", ord("H"): "home", ord("F"): "end"}.get(k, "esc")
            if n == ord("["):
                seq = ""
                while True:
                    k = self._byte(0.05)
                    if k is None:
                        return "esc"
                    seq += chr(k)
                    if k >= 0x40:
                        break
                return self.CSI.get(seq, "unknown")
            return "esc"
        name = _name(c)
        if name:
            return name
        n = 0 if c < 0x80 else 1 if c >> 5 == 6 else 2 if c >> 4 == 14 else 3
        data = bytes([c]) + bytes(self._byte() or 0 for _ in range(n))
        return data.decode("utf-8", "replace")


class WindowsTerminal:
    SPECIAL = {"H": "up", "P": "down", "K": "left", "M": "right", "G": "home", "O": "end",
               "I": "pgup", "Q": "pgdn", "S": "delete", ";": "f1", "?": "f5", "@": "f6"}

    def __enter__(self):
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        k32.GetConsoleMode(h, ctypes.byref(mode))
        k32.SetConsoleMode(h, mode.value | 0x0004)    # enable VT processing
        sys.stdout.write("\x1b[?1049h")
        sys.stdout.flush()
        return self

    def __exit__(self, *a):
        sys.stdout.write("\x1b[?1049l")
        sys.stdout.flush()
        return False

    def size(self):
        s = shutil.get_terminal_size((80, 24))
        return s.columns, s.lines

    def write(self, s):
        sys.stdout.write(s)
        sys.stdout.flush()

    def read_key(self):
        import msvcrt
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            return self.SPECIAL.get(msvcrt.getwch(), "unknown")
        name = _name(ord(ch))
        return name or ch


def open_terminal():
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise SystemExit("nixedit needs an interactive terminal")
    return WindowsTerminal() if os.name == "nt" else UnixTerminal()
