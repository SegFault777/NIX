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
| `--edition E` | Language edition to compile (`2612c`, `2612d` or `2612e`, default `2612e`) |
| `--target T` | Target: other CPUs, Windows or bare metal, see [targets](targets.md) |
| `--version` | Print the NIX version |

## Projects with `nix`

For anything bigger than one file use the project tool:

```sh
python3 bin/nix new hello && cd hello
python3 ../bin/nix run          # build and run src/main.nix
python3 ../bin/nix test         # run tests/*.nix
python3 ../bin/nix fmt          # canonical formatting
```

See [the `nix` tool](nix-tool.md) for the manifest, dependencies and registry.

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
[language specification](language-specification.md) (2612c) with the
[2612d](language-specification-2612d.md) and [2612e](language-specification-2612e.md) addenda,
the [`nix` tool](nix-tool.md), the [language server](language-server.md)
and the [editor](editor.md).
