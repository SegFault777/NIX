# The nixedit editor

`nixedit` is a small full-screen terminal editor that ships with NIX. It works
in any terminal that understands ANSI escape sequences: bash, zsh, fish,
**PowerShell**, Windows Terminal and cmd.exe on Windows 10+. It needs only Python.

```sh
python3 bin/nixedit [file.nix]       # Linux / macOS
.\bin\nixedit.ps1 file.nix           # PowerShell
bin\nixedit.cmd file.nix             # cmd.exe
```

## Screen

* top bar: file name (`*` = unsaved changes) and the NIX version,
* the text with line numbers and syntax colours,
* an **output pane** (build messages, program output, command results),
* a status line with messages and the cursor position.

## Keys

| Key | Action |
|-----|--------|
| Arrows, Home, End, PgUp, PgDn, Delete | Move / delete |
| Tab | Insert four spaces |
| Enter | New line with automatic indentation (after `is`, `then`, `do`, `else`, `struct`) |
| `end`, `else`, `elif` | De-indent automatically when typed on their own line |
| **Ctrl-S** | Save (asks for a name for new files) |
| **Ctrl-B** or **F5** | Build the file |
| **Ctrl-R** or **F6** | Build and run |
| **Ctrl-E** | Open the command line |
| Ctrl-Z | Undo |
| Ctrl-O | Show / hide the output pane |
| F1 | Help in the output pane |
| Ctrl-Q | Quit (press twice if there are unsaved changes) |

Building saves the file first. If the compiler reports an error in the file
being edited, the line is highlighted and the cursor jumps to it.

## Command line (Ctrl-E)

| Command | Meaning |
|---------|---------|
| `build`, `run` | Same as F5 / F6 |
| `asm` | Show the generated assembly in the output pane |
| `save [file]` | Save (optionally under a new name) |
| `open file`, `new` | Open another file / start an empty buffer |
| `!command` | Run `command` in the system shell and show its output |
| `help`, `quit` | Help / leave without asking |

`!` commands use the shell of your platform: `sh` on Linux and macOS,
**PowerShell** (`pwsh` or `powershell`) on Windows, falling back to `cmd`. For
example `!ls -l`, `!Get-ChildItem`, `!objdump -d hello`.

## Running programs on Windows

NIX programs are Linux executables. The editor builds `file.elf` and runs it
through **WSL** (`wsl`). Without WSL the build still works and the editor says
that the program cannot be run here.
