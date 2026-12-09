# Language specification freeze

Editions **2612c**, **2612d** and **2612e** of the NIX language are **frozen**.

| Edition | Normative text | Notes |
|---------|----------------|-------|
| 2612c | [`language-specification.md`](../user/language-specification.md) | First frozen edition. The text is kept byte-for-byte. |
| 2612d | [`language-specification-2612d.md`](../user/language-specification-2612d.md) | 2612c plus the listed additions (generics, slices, unions, labeled loops, ranges, `static`, `alignof`, `use ... as`). |

| 2612e | [`language-specification-2612e.md`](../user/language-specification-2612e.md) | 2612d plus `%=`, local `const`, array `.len`, `ix.target`, x86 port intrinsics, and the target data model. |

The 2612d and 2612e documents are addenda: it states only what changes against 2612c.
Edition 2612d is frozen from the NIX-2612d release on, edition 2612e from NIX-2612e.

## What "frozen" means

1. **Stability.** A program that is valid under edition 2612c has the same
   meaning under every later edition of the compiler. The compiler accepts
   `--edition 2612c`, `2612d` and `2612e` (default: the newest) and rejects
   other values; future compilers will accept all editions they still support.
   Constructs of a newer edition are diagnosed when an older one is selected.
2. **No silent changes.** The text of the specification only changes through
   the *errata* and *edition* processes below. The version history of the
   document is kept in the changelog.
3. **Reserved space.** Words reserved in section 1.6 (`asm`, `extern`, `union`,
   `trait`, `impl`, `generic`, `async`, `await`, `static`, `volatile`, `atomic`,
   `f32`, `f64`; `union` and `static` got their meaning in 2612d) can be given a meaning in a later edition without breaking
   2612c programs, because 2612c programs cannot use them.

## Errata (no new edition)

Clarifications, typo fixes and the resolution of ambiguities in favor of the
behavior of the reference compiler are published as errata appended to the
specification. An erratum may never change the meaning of a program that the
specification already defined.

Compiler bugs that deviate from the specification are fixed in the compiler,
even if programs relied on the buggy behavior (for example, the
mixed-signedness `u32` division fixed in 2612c development).

## New editions

A new edition (named like a release, for example `2703a`) may add features. It
must not change or remove anything defined by an earlier edition, except to
turn undefined behavior into defined behavior. Each edition ships:

* the new specification text with a change list against the previous edition,
* conformance tests for every new rule,
* the `--edition` value that selects it.

A feature is added by an edition only if it is expressible without changing
the meaning of existing programs. Planned candidates are listed in the
[roadmap](roadmap.md).

## Conformance tests

`tests/cases/` and `tests/errors/` hold executable examples and required
diagnostics; `tests/fuzz_expr.py` checks the integer rules (specification 6.3
to 6.5) against an independent model. A change that makes one of them fail is
either a compiler bug or needs an erratum or edition.

## Edition 2612d record

* Gating: every new construct calls `need_edition()` in the parser and is an
  error under `--edition 2612c` (`tests/errors/gate_*`).
* The only word that was not reserved in 2612c and became a keyword is
  `alignof`; 2612c programs using it as an identifier keep working under
  `--edition 2612c` (`tests/compat/alignof_ident`).
* Regression guard: `tests/run_tests.sh` compiles 14 programs under
  `--edition 2612c` and compares their output.
* Not part of the language definition: libix additions (`ix.vec`, `ix.slice`,
  `io.print_bytes`) and the tools `nix`, `nix fmt` and `nixedit`.

## Edition 2612e record

* Gating: `%=`, local `const` (parser) and array `.len` (type checker, per module
  edition) are errors under older editions (`tests/errors/gate_*`). `ix.target`,
  `outb`, `inb`, `halt` and the targets add no syntax; they cannot change the meaning
  of existing programs (a program that defines its own `outb` shadows the intrinsic).
* Regression guard: `tests/run_tests.sh` compiles 14 programs under `--edition 2612c`
  and 18 under `--edition 2612d`.
* The default target `x86_64-unknown-linux-gnu` produces the same code as before
  for all programs of the older editions.
* Not part of the language definition: the language server `nixls`, the VS Code
  extension, the back ends and the target list (only the data model in E5 is normative).
