# Getting started

## Requirements

* Python 3.8 or newer. That is the whole toolchain: NIX has its own
  assembler and ELF writer, so no C compiler, `nasm`, `ld` or libc is needed.
* To **run** programs: Linux on x86-64 (NIX produces Linux ELF executables).
  On Windows, install WSL; `nixc --run` and the editor's run key use it
  automatically. macOS can build but not run the programs.

## Your first program

Create `hello.nix`:

```nix
module hello
use ix.io

proc main() -> i32 is
    io.println("Hello, NIX!")
    return 0
end
```

Build and run it:

```sh
python3 bin/nixc hello.nix -o hello
./hello
```

or in one step: `python3 bin/nixc --run hello.nix`.

### PowerShell / cmd

```powershell
.\bin\nixc.ps1 hello.nix -o hello.elf
wsl ./hello.elf                       # run the Linux program through WSL
.\bin\nixedit.ps1 hello.nix           # edit, build and run from the editor
```

## Compiler options

| Option | Meaning |
|--------|---------|
| `-o FILE` | Output file |
| `-S`, `--emit-asm` | Write NASM-syntax assembly instead of an executable |
| `--listing` | Print `address  machine-code  assembly` for every instruction |
| `--run` | Run the program after building |
| `-I DIR` | Extra directory searched for modules |
| `--edition E` | Language edition to compile (only `2612c`) |
| `--version` | Print the NIX version |

## Looking at what the compiler does

```sh
python3 bin/nixc -S hello.nix            # assembly text
python3 bin/nixc --listing hello.nix     # bytes next to assembly
```

The assembly is standard Intel syntax; it has been assembled successfully with
GNU `as -msyntax=intel`.

## Errors

Errors are reported as `file:line: error: message`, for example
`prog.nix:3: error: cannot use ^u8 where i32 is expected`.

Next: the [language tour](language-tour.md), the
[language specification](language-specification.md) and the [editor](editor.md).
