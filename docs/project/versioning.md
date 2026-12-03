# Versioning

NIX releases are named **NIX-YYMMx**:

* `YY` - two-digit year,
* `MM` - two-digit month of the release cycle,
* `x` - a lowercase letter naming the revision inside the cycle
  (`a` is the first, `b` the next, ...).

`NIX-2612a` and `NIX-2612b` are the first two revisions of the December 2026
cycle; `NIX-2612b` is the current in-development version.

## Rules

* The version string lives in `compiler/nixc/version.py`.
* Until a stable release is announced, any revision may change the language
  or libix API. Changes are recorded in the [changelog](changelog.md).
* `nixc --version` prints the version of the compiler; the editor shows it in its top bar.
