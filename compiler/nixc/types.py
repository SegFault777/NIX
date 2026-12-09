# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""NIX type system: integer, bool, pointer, array and struct types."""


class Type:
    kind = ""

    def __repr__(self):
        return type_str(self)


class IntT(Type):
    kind = "int"

    def __init__(self, name, size, signed):
        self.name, self.size, self.signed = name, size, signed


class PrimT(Type):
    def __init__(self, name, kind, size):
        self.name, self.kind, self.size = name, kind, size


class Ptr(Type):
    kind = "ptr"

    def __init__(self, to):
        self.to = to


class Arr(Type):
    kind = "arr"

    def __init__(self, n, of):
        self.n, self.of = n, of


class EnumT(Type):
    kind = "enum"

    def __init__(self, name, sym=None):
        self.name, self.sym = name, sym
        self.base = I32
        self.members = []       # (name, value)


class FnT(Type):
    kind = "fn"

    def __init__(self, params, ret):
        self.params, self.ret = params, ret


class Slice(Type):
    """[]T: a (pointer, length) pair, 16 bytes."""
    kind = "slice"

    def __init__(self, of):
        self.of = of
        self.size, self.align = 2 * PTR_SIZE, PTR_SIZE


class Struct(Type):
    kind = "struct"

    def __init__(self, name, sym=None):
        self.name, self.sym = name, sym
        self.fields = []        # (name, type, offset)
        self.size, self.align = 0, 1
        self.laid, self.busy = False, False
        self.union = False
        self.gen = None             # (generic symbol, type arguments) for instances


I8, I16, I32, I64 = (IntT("i8", 1, True), IntT("i16", 2, True),
                     IntT("i32", 4, True), IntT("i64", 8, True))
U8, U16, U32, U64 = (IntT("u8", 1, False), IntT("u16", 2, False),
                     IntT("u32", 4, False), IntT("u64", 8, False))
BOOL = PrimT("bool", "bool", 1)
VOID = PrimT("void", "void", 0)
LIT = PrimT("integer constant", "lit", 8)   # untyped integer literal
NIL = PrimT("nil", "nil", 8)

USIZE = U64        # the pointer-sized unsigned type of the selected target
ISIZE = I64
PTR_SIZE = 8


def configure(ptr_bits):
    """Select the pointer width of the target (32 or 64).  Call before compiling."""
    global USIZE, ISIZE, PTR_SIZE
    PTR_SIZE = ptr_bits // 8
    USIZE, ISIZE = (U32, I32) if ptr_bits == 32 else (U64, I64)
    BUILTIN["usize"], BUILTIN["isize"] = USIZE, ISIZE
BUILTIN = {"i8": I8, "i16": I16, "i32": I32, "i64": I64, "isize": I64,
           "u8": U8, "u16": U16, "u32": U32, "u64": U64, "usize": U64,
           "bool": BOOL, "void": VOID}
_BY_SHAPE = {(t.size, t.signed): t for t in (I8, I16, I32, I64, U8, U16, U32, U64)}


def is_intlike(t):
    return t.kind in ("int", "lit", "bool", "enum")


def is_scalar(t):
    return t.kind in ("int", "lit", "bool", "enum", "ptr", "nil", "fn")


def rep(t):
    """Machine representation: enums use their base, bool is a byte."""
    if t.kind == "enum":
        return t.base
    if t.kind == "bool":
        return U8
    return t


def is_signed(t):
    r = rep(t)
    return r.kind == "int" and r.signed or r.kind == "lit"


def is_aggregate(t):
    return t.kind in ("arr", "struct", "slice")


def is_struct_like(t):
    """Types passed by hidden pointer and returned through one: structs and slices."""
    return t.kind in ("struct", "slice")


def decay(t):
    return Ptr(t.of) if t.kind == "arr" else t


def size_of(t):
    k = t.kind
    if k == "arr":
        return t.n * size_of(t.of)
    if k in ("struct", "slice"):
        return t.size
    if k == "enum":
        return t.base.size
    return t.size if k in ("int", "bool", "lit", "nil") else PTR_SIZE if k in ("ptr", "fn") else 0


def align_of(t):
    if t.kind == "arr":
        return align_of(t.of)
    if t.kind in ("struct", "slice"):
        return t.align
    return max(1, size_of(t))


def align_up(n, a):
    return (n + a - 1) // a * a


def same(a, b):
    if a is b:
        return True
    if a.kind != b.kind:
        return False
    if a.kind == "ptr":
        return same(a.to, b.to)
    if a.kind == "arr":
        return a.n == b.n and same(a.of, b.of)
    if a.kind == "slice":
        return same(a.of, b.of)
    if a.kind == "fn":
        return (len(a.params) == len(b.params) and same(a.ret, b.ret)
                and all(same(x, y) for x, y in zip(a.params, b.params)))
    return False


def promote(a, b):
    """C-like usual arithmetic conversions for integers."""
    a, b = rep(a), rep(b)
    if a is LIT and b is LIT:
        return LIT
    if a is LIT:
        a = b
    if b is LIT:
        b = a
    w = max(a.size, b.size)
    if w < 4:
        return I32
    if a.size == b.size:
        return _BY_SHAPE[(w, a.signed and b.signed)]
    return a if a.size > b.size else b


def type_str(t):
    k = t.kind
    if k == "ptr":
        return "^" + type_str(t.to)
    if k == "arr":
        return f"[{t.n}]{type_str(t.of)}"
    if k == "slice":
        return f"[]{type_str(t.of)}"
    if k == "fn":
        ps = ", ".join(type_str(p) for p in t.params)
        return f"proc({ps})" + ("" if t.ret is VOID else f" -> {type_str(t.ret)}")
    return t.name
