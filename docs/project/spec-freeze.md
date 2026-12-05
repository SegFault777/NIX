# Language specification freeze

Edition **2612c** of the NIX language is **frozen**. The normative text is
[`docs/user/language-specification.md`](../user/language-specification.md).

## What "frozen" means

1. **Stability.** A program that is valid under edition 2612c has the same
   meaning under every later edition of the compiler. The compiler accepts
   `--edition 2612c` and rejects other values; future compilers will accept all
   editions they still support.
2. **No silent changes.** The text of the specification only changes through
   the *errata* and *edition* processes below. The version history of the
   document is kept in the changelog.
3. **Reserved space.** Words reserved in section 1.6 (`asm`, `extern`, `union`,
   `trait`, `impl`, `generic`, `async`, `await`, `static`, `volatile`, `atomic`,
   `f32`, `f64`) can be given a meaning in a later edition without breaking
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
