# Licensing

| Component | License | SPDX |
|-----------|---------|------|
| Compiler (`compiler/`), libix (`libix/`), tools, tests, examples | GNU GPL v3.0 or later | `GPL-3.0-or-later` |
| Documentation (`docs/`, `README.md`, `CHANGELOG.md`) | GNU GPL v3.0 or later | `GPL-3.0-or-later` |
| Logo (`assets/logo/*.png`) | Creative Commons Attribution 4.0 International | `CC-BY-4.0` |

The full GPL text is in [`LICENSE`](../../LICENSE); the CC BY 4.0 legal code
is in [`assets/logo/LICENSE`](../../assets/logo/LICENSE).

## Using the logo

You may use and adapt the logo, including commercially, if you credit the NIX
project, link to <https://creativecommons.org/licenses/by/4.0/>, and say if you
changed it. See [`assets/logo/README.md`](../../assets/logo/README.md).

## Programs built with NIX

`nixc` compiles the parts of libix a program uses into the executable, and
libix is GPL-3.0-or-later. Distributing a binary produced by `nixc` therefore
means distributing a work that includes libix code and must comply with the GPL. The source code of your own program stays
yours; the license choice for programs is a consequence of libix's license.
A library exception (LGPL-style) may be considered in the future; see the
roadmap. This is not legal advice.
