# Editor internals

`compiler/nixedit/` is split so that everything except the terminal can be
tested headlessly.

| Module | Role |
|--------|------|
| `buffer.py` | Lines, cursor, insert/delete, auto-indent and dedent, undo (200 snapshots), file load/save |
| `highlight.py` | Per-character colour classes (keywords, types, strings, numbers, comments) and ANSI rendering of a visible slice |
| `term.py` | `UnixTerminal` (termios raw mode, escape-sequence parser), `WindowsTerminal` (msvcrt, VT mode enabled with `SetConsoleMode`), `FakeTerminal` for tests |
| `actions.py` | `build`, `run`, `assembly`, `format_text`, `shell_command`: pure functions returning lines |
| `editor.py` | Layout, rendering, key handling, command line, `main()` |

## Keys

Terminals return symbolic names (`up`, `ctrl-s`, `f5`, ...) or a single
character. The editor never sees raw escape sequences.

## Build and run

`actions.build()` calls the compiler in-process (`compile_program`) and writes
`<file>` (or `<file>.elf` on Windows). A `NixError` located in the edited file
is turned into `(error_line)` so the editor can highlight and jump to it.
`actions.run()` runs the binary with a 10 s timeout, stdin closed; on Windows
it goes through `wsl wslpath` / `wsl`. `shell_command()` uses `/bin/sh`, or
PowerShell (`pwsh`, then `powershell`), or `cmd /c`.

## Formatting and projects

`Editor.format()` (Ctrl-F, command `fmt`) calls `actions.format_text()`, which
wraps `nixfmt.format_source`. The result replaces `buf.lines` as
`new.split("\n")`: `Buffer.text` is `"\n".join(lines)`, so the formatter's
final newline is kept as a trailing empty line. (A `rstrip("\n")` here lost
the newline on save.) The edit is one undo snapshot.

When the edited file has a `nix.toml` in a parent directory, `actions.build()`
builds the whole project through `nixpkg.project` (dependencies, edition) and
maps errors back to the edited file.

## Testing

`tests/test_editor.py` drives the whole editor with `FakeTerminal` key
scripts (typing a program, building, jumping to errors, running shell commands)
and tests `Buffer` directly. The real terminals were exercised through a pty.
