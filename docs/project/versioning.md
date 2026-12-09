# Versioning

NIX releases are named **NIX-YYMMx**:

* `YY` - two-digit year (`26` = 2026),
* `MM` - month of the release cycle (`01`-`12`),
* `x` - a lowercase letter naming the revision inside the cycle
  (`a` is the first, `b` the next, ...).

`NIX-2612a` to `NIX-2612e` are the first five revisions of the December 2026
cycle; `NIX-2612e` is the current version.

## Language edition and release

The **language edition** has the same form as a release name without the
prefix (`2612c`). It names the version of the language specification, which
changes much less often than the compiler. Editions `2612c`, `2612d` and `2612e` are
[frozen](spec-freeze.md). A release implements one or more editions;
`nixc --version` prints the release, `nixc --edition 2612c` (or `2612d`, `2612e`)
selects the edition. `nix --version` prints the release too.

## Rules

* The version string and edition live in `compiler/nixc/version.py`.
* Before the language freeze (2612a, 2612b) any revision could change the
  language. From edition 2612c on the language only grows (see the
  [freeze policy](spec-freeze.md)); the compiler, libix and tools may change
  freely.
* libix has no separate version; it ships with the release.
* Changes are recorded in the [changelog](changelog.md).
