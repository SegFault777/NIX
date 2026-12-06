# NIX Language Specification - Edition 2612d

**Status: normative addendum to edition 2612c.** Edition **2612d** (December
2026) is defined as the frozen text of
[edition 2612c](language-specification.md) plus the changes in this document.
The 2612c text is unchanged. Every program that is valid under 2612c has the
same meaning under 2612d ([freeze policy](../project/spec-freeze.md)).
The compiler selects the edition with `--edition 2612c` or `--edition 2612d`
(default: the newest). A construct introduced here is an error under 2612c with
the message `... requires language edition 2612d`.

Chapter numbers refer to the 2612c specification.

## Contents

* [D1. Changes to lexical structure (1)](#d1-changes-to-lexical-structure)
* [D2. Modules (2)](#d2-modules)
* [D3. Types (3)](#d3-types): slices, unions, generic types
* [D4. Declarations (4)](#d4-declarations): generic procedures
* [D5. Statements (5)](#d5-statements): labels, ranges, `for` forms, `static`
* [D6. Expressions (6)](#d6-expressions): slicing, indexing, `alignof`
* [D7. Memory model and checks (7, 9)](#d7-memory-model-and-checks)
* [D8. Standard library additions](#d8-standard-library-additions)
* [D9. Grammar additions](#d9-grammar-additions)
* [D10. Change list and compatibility](#d10-change-list-and-compatibility)

## D1. Changes to lexical structure

Under 2612d the words `union`, `static` and `alignof` are keywords. Of the
words reserved in 2612c section 1.6, `union` and `static` now have a meaning;
`asm extern trait impl generic async await volatile atomic f32 f64` stay
reserved. `alignof` was **not** reserved in 2612c, so it is a plain identifier
under `--edition 2612c` and a keyword only under 2612d. A 2612c program that
used `alignof` as a name must be compiled with `--edition 2612c`
(`tests/compat/alignof_ident`).

## D2. Modules

`use path as name` binds the module under `name` instead of the last component
of the path. Two `use` declarations in one module must bind different names;
otherwise the program is in error (`... must be unique`, as for 2612c).
`use` declarations may appear in any order; tools such as `nix fmt` sort them
but the order has no meaning.

## D3. Types

### D3.1 Slices

`[]T` is the *slice type*: a view of consecutive `T` objects. A slice value is
16 bytes (alignment 8): a pointer `ptr: ^T` and a length `len: usize`, stored
in this order. Slices are values: assignment, parameters, results and struct
fields copy the two words, not the elements.

* `s.ptr` and `s.len` are readable fields. They are not assignable and a slice
  has no other fields (`error: ... has no field`).
* An array `[N]T` converts implicitly to `[]T` (pointer to the first element,
  length `N`) when it is an lvalue. A string literal converts to `[]u8` (the
  length excludes the terminating zero byte). A `^T` does **not** convert to a
  slice (`cannot use ^T where []T is expected`).
* Two slice types are the same type if and only if their element types are.

### D3.2 Unions

`type U = union ... end` declares a *union*: fields are declared like struct
fields, but all of them start at offset 0. The size is that of the largest
field rounded up to the largest alignment. Field access `u.f` reinterprets the
same bytes; reading a field other than the one last written yields the stored
bytes viewed as that type (the result for bytes that do not form a valid value
of the field type is unspecified, but never undefined behaviour).

A union literal `U { f: e }` initialises at most one field; naming two fields
is an error (`a union literal initialises at most one field`). The remaining
bytes are zero. Unions may be used wherever a struct may (parameters, results,
fields of structs, array elements) and take part in `sizeof` and `alignof`.

### D3.3 Generic types

`type Name[T, U] = struct ... end` (or `union`) declares a generic type with
one or more type parameters. A generic type must always be written with
arguments: `Name[i32, bool]`, also in struct literals
(`Pair[i32, bool] { first: 1, second: true }`). Writing `Name` alone is an
error (`needs type arguments`). Each distinct argument list denotes one
distinct instantiated type; instantiation substitutes the arguments for the
parameters everywhere in the declaration. A generic type may refer to itself
through a pointer (`next: ^Node[T]`) but, as for any struct, not by value.

## D4. Declarations

### D4.1 Generic procedures

`proc name[T, U](params) -> R is ... end` declares a generic procedure. Type
parameters are visible in parameter types, the result type and the body
(including `sizeof(T)`, `alignof(T)`, `cast(T, e)`). The procedure is compiled
once for every distinct list of type arguments it is used with
(*monomorphisation*); instances have independent `static` variables.

A call supplies the type arguments in one of two ways:

1. *Explicitly*: `f[i64](a, b)`.
2. By *inference*: each type parameter is determined by unifying the parameter
   types with the types of the arguments left to right (through pointers,
   slices, arrays, procedure types and generic type arguments). Untyped
   integer constants infer as `i64`. If some parameter is not determined the
   program is in error (`cannot infer type parameter`).

All uses of the parameter must type-check for the argument chosen; errors in
the body are reported when an instance is created. A generic procedure used as
a value must be instantiated explicitly. Generic procedures may be `pub`.

## D5. Statements

### D5.1 Labeled loops

`name: while ... end`, `name: loop ... end` and `name: for ... end` give a loop
a label. `break name` and `continue name` leave or continue the labeled loop
instead of the innermost one; the label must belong to an enclosing loop of the
same procedure (`no enclosing loop is labeled 'name'`). `defer` statements of
all blocks left by the jump run as usual. Labels live in their own namespace.

### D5.2 Ranges

* `a..=b` is the *inclusive range*. In `for i in a..=b` the loop runs for every
  `i` from `a` to `b` including `b`; if `a > b` the body does not run. It is
  correct for `b` equal to the maximum value of the type (no overflow).
* `when a..=b` in a `match` is a *range pattern* that matches every value in
  the closed interval. `a` and `b` must be constants and `a <= b` (otherwise
  `empty range`). Range
  patterns and single patterns share the 2612c rule that no value may be
  matched by two `when` clauses; overlapping intervals are an error
  (`overlapping`).

### D5.3 `for` over arrays and slices

* `for x in e do` where `e` is an array or slice runs once per element in
  order; `x` is read-only (like the loop variable of a range loop) and has the
  element type; the length is evaluated once, before the first iteration.
* `for i, x in e do` additionally binds the zero-based index `i` of type
  `usize`, also read-only.
* The range form of 2612c (`for i in a..b`) is unchanged.

### D5.4 `static` local variables

`static var x: T [= const]` inside a procedure declares a variable with
**static storage duration**: it is initialised once, before `main` runs, with
a constant expression (zero when omitted) and keeps its value across calls. It
is visible only in the enclosing scope. Each instance of a generic procedure
has its own copy. `static val` is not part of 2612d.

## D6. Expressions

### D6.1 Indexing slices

`s[i]` has type `T` and is an lvalue. The index may have any integer type; it
is checked against `s.len` and a bounds violation **traps** (see D7).

### D6.2 Slicing

For an array, a slice or a `^[N]T` the forms

| Form | Elements |
|------|----------|
| `e[a..b]` | `a` up to but excluding `b` |
| `e[a..=b]` | `a` up to and including `b` |
| `e[a..]` | `a` to the end |
| `e[..b]` | start up to but excluding `b` |

yield a `[]T` that refers to the same elements (no copy). The bounds are
`usize`-compatible integers. The condition `a <= b <= len` (`a <= b < len` for
`..=`) is checked at run time; if it fails the program traps.

### D6.3 `alignof`

`alignof(T)` is a constant of type `usize` giving the alignment of `T` in
bytes, in the same way as `sizeof(T)`. It may be used in constant expressions.

## D7. Memory model and checks

A failed slice check calls the runtime helper `__nix_oob`, which writes
`index or slice bound out of range` to standard error and terminates the
process with **exit status 134** (SIGABRT convention). This is a *trap*, not
undefined behaviour. Bounds checks apply to slices only; indexing arrays and
pointers keeps the 2612c rules (chapter 9). A slice that outlives the storage
it refers to (a `region`, a freed block, a returned local) is subject to the
same undefined behaviour as a dangling pointer.

Unions add no new undefined behaviour. Chapter 10 additionally records:
sizes and alignments of slices (16, 8) and unions (D3.2).

## D8. Standard library additions

* `ix.vec`: `Vec[T]` growable array: `vec.new[T]()`, `push`, `pop`, `items`
  (returns `[]T`), `clear`, `free`.
* `ix.slice`: `copy`, `fill`, `reverse`, `sort` (quicksort with insertion sort
  for short ranges; `sort[T](s, less)` takes a `proc(T, T) -> bool`).
* `ix.io`: `print_bytes`, `println_bytes` write a `[]u8`.

These are library features and not part of the language definition; see the
[libix reference](libix-reference.md).

## D9. Grammar additions

Additions and replacements to chapter 11 (notation as there):

```
item         = ... | "use" path [ "as" NAME ]
proc_decl    = "proc" NAME [ tparams ] "(" [ param { "," param } ] ")" [ "->" type ] "is" block "end"
type_decl    = "type" NAME [ tparams ] "=" ( struct | union | enum | type )
tparams      = "[" NAME { "," NAME } "]"
union        = "union" { NAME ":" type [ "," ] } "end"

type         = "^" type | "[" "]" type | "[" expr "]" type | proc_type | path [ targs ]
targs        = "[" type { "," type } "]"

statement    = ... | [ NAME ":" ] ( while | loop | for )
             | "static" "var" NAME [ ":" type ] [ "=" expr ]
             | "break" [ NAME ] | "continue" [ NAME ]
for          = "for" [ NAME "," ] NAME "in" ( expr ".." expr | expr "..=" expr | expr ) "do" block "end"
match        = "match" expr "do" { "when" pattern { "," pattern } "then" block } [ "else" block ] "end"
pattern      = expr [ "..=" expr ]

primary      = ... | "alignof" "(" type ")"
             | path [ targs ] "{" [ NAME ":" expr { "," NAME ":" expr } ] "}"
postfix      = ... | "[" [ expr ] ( ".." | "..=" ) [ expr ] "]"
call         = postfix [ "[" type { "," type } "]" ] "(" [ expr { "," expr } ] ")"
```

The ambiguity between indexing and explicit type arguments (`f[i32](x)` versus
`a[i](x)`) is resolved by name resolution: if the name before `[` denotes a
generic procedure, the bracket holds type arguments.

## D10. Change list and compatibility

| Feature | Gate under `--edition 2612c` | Tests |
|---------|------------------------------|-------|
| Generic types and procedures | `generic declarations`, `generic types` | `cases/generics`, `errors/gate_generic`, `errors/generic_noinfer`, `errors/generic_needs_args` |
| Slices, slicing, bounds traps | `slice types`, `slicing` | `cases/slices`, `errors/gate_slice`, `errors/slice_*`, `errors/slit_field`, `traps/*` |
| Unions | `'union'` | `cases/edition_2612d`, `errors/gate_union`, `errors/union_two_fields` |
| Labeled loops | `loop labels` | `cases/edition_2612d`, `errors/gate_label`, `errors/label_unknown` |
| `..=` and range patterns | `inclusive ranges`, `range patterns` | `cases/edition_2612d`, `cases/range_max`, `errors/gate_range`, `errors/match_overlap` |
| `for x in`, `for i, x in` | `'for x in <array or slice>'`, `'for i, x in ...'` | `cases/slices` |
| `static var` | keyword `static` stays reserved | `cases/edition_2612d` |
| `alignof` | identifier under 2612c | `compat/alignof_ident`, `cases/edition_2612d` |
| `use ... as` | `'use ... as'` | `cases/generics`, `errors/alias_clash` |

No 2612c construct changed its meaning. Programs that are valid under 2612c and
use none of the above compile identically (the `edition-2612c/*` loop in
`tests/run_tests.sh` runs 14 programs under `--edition 2612c`).
