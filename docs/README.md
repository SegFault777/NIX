# NIX documentation (NIX-2612e)

All documentation is written in English.

## For NIX programmers: `user/`

* [Getting started](user/getting-started.md) - run the compiler, first program
* [Language tour](user/language-tour.md) - the language by example
* [**Language specification**](user/language-specification.md) - normative, edition 2612c, **frozen**
* [**Language specification, edition 2612d**](user/language-specification-2612d.md) - addendum to 2612c, **frozen**
* [**Language specification, edition 2612e**](user/language-specification-2612e.md) - addendum to 2612d, **frozen**
* [Targets](user/targets.md) - Linux x86-64/x86/AArch64, Windows, freestanding
* [Language server and VS Code](user/language-server.md)
* [The `nix` tool](user/nix-tool.md) - projects, dependencies, tests, `nix fmt`
* [libix reference](user/libix-reference.md) - the standard library
* [The nixedit editor](user/editor.md) - editing and building from the terminal

## For contributors: `dev/`

* [Architecture](dev/architecture.md) - how the pieces fit together
* [Compiler internals](dev/compiler-internals.md) - every compiler stage
* [x86-64 backend](dev/x86-64-backend.md) - registers, ABI, encoder, ELF
* [libix internals](dev/libix-internals.md) - allocator and arena design
* [Editor internals](dev/editor-internals.md)
* [Back ends](dev/backends.md) - x86-64, AArch64, x86-32, PE
* [Language server internals](dev/lsp-internals.md)
* [Tools internals](dev/tools-internals.md) - `nix` project tool and `nix fmt`
* [Building and testing](dev/building-and-testing.md) - includes spec-to-test map
* [Coding style](dev/coding-style.md)
* [Contributing](dev/contributing.md)

## About the project: `project/`

* [Design philosophy](project/design-philosophy.md)
* [Language specification freeze](project/spec-freeze.md)
* [Versioning](project/versioning.md)
* [Roadmap](project/roadmap.md)
* [Licensing](project/licensing.md)
* [Changelog](project/changelog.md)
