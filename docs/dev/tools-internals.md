# Tools internals: `nix` and `nix fmt`

## Formatter (`compiler/nixfmt/format.py`)

`format_source(text)` tokenises every line with the compiler lexer and rebuilds
the line with canonical spacing; it never changes tokens. It tracks block depth
from the keywords that open and close blocks (`is then do else struct union enum
match region loop ... end`), indents `elif`, `else`, `when` and `end` like the
opening construct, collapses blank lines, aligns end-of-line comments to two
spaces and sorts runs of consecutive `use` lines. Files that do not tokenise
raise `FormatError`. `tests/test_fmt.py` checks idempotence, token-multiset
equality and that the repository itself is formatted. When adding a keyword that
is written as a call (`enum(u8)`, `sizeof(...)`), add it to `CALL_KW`.

## Project tool (`compiler/nixpkg/`)

| Module | Role |
|--------|------|
| `toml.py` | Minimal TOML subset reader/writer (tables, strings, inline tables) |
| `semver.py` | Versions and requirements (`^`, `~`, comparison operators) |
| `manifest.py` | `nix.toml` parsing and validation (names, edition, dependency forms) |
| `registry.py` | Directory / `file://` / http(s) registry: `<name>/index.json`, `.nixpkg` archives |
| `resolver.py` | Highest version satisfying all requirements; keeps locked versions unless updating |
| `lock.py` | `nix.lock` read/write; checksums, `path+` sources |
| `project.py` | Finds the root, resolves, builds with `nixc` (passing each package's edition) |
| `tester.py` | Runs `tests/*.nix` and compares with `.out` |
| `scaffold.py` | `nix new` / `nix init` templates |
| `cli.py` | Argument parsing and the commands |

Packages are gzip tar archives with fixed timestamps, owners and ordering so
that the same sources give the same sha256. Dependencies are loaded as module
roots (`Loader.packages`): `use util` loads the dependency's `src/lib.nix` and
`use util.sub` loads `src/sub.nix`.
Tests (`tests/test_nixpkg.py`) use temp directories and set `NIX_REGISTRY` and
`NIX_CACHE` so `~/.nix` is never touched.

## Limits

No remote publish, no yanking, no feature flags; generic instances are not
shared across packages.
