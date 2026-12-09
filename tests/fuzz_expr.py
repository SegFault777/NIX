# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Property test for the code generator.

Random integer programs (mixed widths, wrap-around, shifts, division, calls,
branches, loops) are compiled and run; their output is compared with a Python
model of the language semantics (usual arithmetic conversions, wrap-around,
truncating division).

usage: python3 tests/fuzz_expr.py [COUNT] [FIRST_SEED] [TARGET]
"""
import random
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "compiler"))

from nixc import types as T            # noqa: E402
from nixc.sema import c_div, wrap      # noqa: E402

TYPES = {"i8": T.I8, "i16": T.I16, "i32": T.I32, "i64": T.I64,
         "u8": T.U8, "u16": T.U16, "u32": T.U32, "u64": T.U64}
OPS = ["+", "-", "*", "band", "bor", "bxor", "shl", "shr", "/", "%"]


def arith(op, av, at, bv, bt):
    """Value and type of `a op b` under NIX semantics."""
    rt = T.promote(at, at) if op in ("shl", "shr") else T.promote(at, bt)
    if rt is not T.LIT:
        av = wrap(av, rt)
        if op not in ("shl", "shr"):
            bv = wrap(bv, rt)
    if op == "+":
        v = av + bv
    elif op == "-":
        v = av - bv
    elif op == "*":
        v = av * bv
    elif op == "/":
        v = c_div(av, bv)
    elif op == "%":
        v = av - bv * c_div(av, bv)
    elif op == "band":
        v = av & bv
    elif op == "bor":
        v = av | bv
    elif op == "bxor":
        v = av ^ bv
    elif op == "shl":
        v = av << bv
    else:
        v = av >> bv
    return wrap(v, T.I64 if rt is T.LIT else rt), rt


class Lit:
    def __init__(self, v):
        self.v = v

    def src(self):
        return str(self.v)

    def ev(self, env):
        return self.v, T.LIT


class Var:
    def __init__(self, name):
        self.name = name

    def src(self):
        return self.name

    def ev(self, env):
        return env[self.name]


class Bin:
    def __init__(self, op, a, b):
        self.op, self.a, self.b = op, a, b

    def src(self):
        return f"({self.a.src()} {self.op} {self.b.src()})"

    def ev(self, env):
        av, at = self.a.ev(env)
        bv, bt = self.b.ev(env)
        return arith(self.op, av, at, bv, bt)


class Fix:
    """`(b) bor 1` (never zero) or `(b) band 15` (valid shift count)."""

    def __init__(self, inner, op, k):
        self.inner, self.op, self.k = inner, op, k

    def src(self):
        return f"(({self.inner.src()}) {self.op} {self.k})"

    def ev(self, env):
        v, t = self.inner.ev(env)
        return arith(self.op, v, t, self.k, T.LIT)


class Call:
    """f(a, b) = a * 3 + b on i64 arguments."""

    def __init__(self, a, b):
        self.a, self.b = a, b

    def src(self):
        return f"f(cast(i64, {self.a.src()}), cast(i64, {self.b.src()}))"

    def ev(self, env):
        av, _ = self.a.ev(env)
        bv, _ = self.b.ev(env)
        return wrap(wrap(av, T.I64) * 3 + wrap(bv, T.I64), T.I64), T.I64


def gen_expr(r, vars_, depth):
    if depth == 0 or r.random() < 0.25:
        return Var(r.choice(vars_)) if r.random() < 0.55 else Lit(r.randint(0, 300))
    if r.random() < 0.1:
        return Call(gen_expr(r, vars_, depth - 1), gen_expr(r, vars_, depth - 1))
    op = r.choice(OPS)
    a, b = gen_expr(r, vars_, depth - 1), gen_expr(r, vars_, depth - 1)
    if op in ("/", "%"):
        b = Fix(b, "bor", 1)
    elif op in ("shl", "shr"):
        b = Fix(b, "band", 15)
    return Bin(op, a, b)


def gen_program(seed):
    r = random.Random(seed)
    n = r.randint(3, 9)
    names = [f"v{i}" for i in range(n)]
    vtype = {v: r.choice(list(TYPES)) for v in names}
    env = {}
    out = ["use ix.io", "proc f(a: i64, b: i64) -> i64 is", "    return a * 3 + b", "end",
           "proc main() -> i32 is"]
    for v in names:
        init = r.randint(0, 100)
        out.append(f"    var {v}: {vtype[v]} = {init}")
        env[v] = (init, TYPES[vtype[v]])
    model_stmts = []
    for _ in range(r.randint(6, 14)):
        v = r.choice(names)
        t = TYPES[vtype[v]]
        e = gen_expr(r, names, r.randint(1, 4))
        kind = r.random()
        if kind < 0.55:
            out.append(f"    {v} = cast({vtype[v]}, {e.src()})")
            model_stmts.append(("set", v, e, None))
        elif kind < 0.7:
            op = r.choice(["+", "-", "*"])
            out.append(f"    {v} {op}= {e.src()}")
            model_stmts.append(("aug", v, e, op))
        elif kind < 0.85:
            cmp_ = r.choice(["<", ">", "==", "!="])
            lim = r.randint(0, 100)
            out += [f"    if ({e.src()}) {cmp_} {lim} then", f"        {v} += 1", "    else",
                    f"        {v} -= 2", "    end"]
            model_stmts.append(("if", v, e, (cmp_, lim)))
        else:
            out += ["    for k in 0..3 do", f"        {v} += cast({vtype[v]}, {e.src()})", "    end"]
            model_stmts.append(("loop", v, e, None))
    for v in names:
        out += [f"    io.print_i64(cast(i64, {v}))", "    io.putc(' ')"]
    out += ["    io.putc('\\n')", "    return 0", "end"]

    for kind, v, e, extra in model_stmts:
        t = TYPES[vtype[v]]
        cur, _ = env[v]
        if kind == "set":
            val, _ = e.ev(env)
            env[v] = (wrap(val, t), t)
        elif kind == "aug":
            val, et = e.ev(env)
            res, _ = arith(extra, cur, t, val, et)
            env[v] = (wrap(res, t), t)
        elif kind == "if":
            val, et = e.ev(env)
            cmp_, lim = extra
            # compare in the promoted type of (value, literal)
            ct = T.promote(et, T.LIT)
            a = wrap(val, ct) if ct is not T.LIT else val
            ok = {"<": a < lim, ">": a > lim, "==": a == lim, "!=": a != lim}[cmp_]
            d = 1 if ok else -2
            res, _ = arith("+", cur, t, d, T.LIT)
            env[v] = (wrap(res, t), t)
        else:
            for _ in range(3):
                cur, _ = env[v]
                val, et = e.ev(env)
                res, _ = arith("+", cur, t, wrap(val, t), t)
                env[v] = (wrap(res, t), t)
    expected = " ".join(str(wrap(env[v][0], T.I64)) for v in names) + " \n"
    return "\n".join(out) + "\n", expected


def main():
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    first = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    target = None
    if len(sys.argv) > 3:
        sys.path.insert(0, str(ROOT / "tests"))
        from nixc.targets import resolve
        import run_targets
        target = resolve(sys.argv[3])
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        for seed in range(first, first + count):
            src, expected = gen_program(seed)
            f = Path(tmp) / "p.nix"
            f.write_text(src)
            exe = str(Path(tmp) / ("p" + (target.suffix if target else "")))
            cmd = [sys.executable, str(ROOT / "bin" / "nixc"), str(f), "-o", exe]
            if target:
                cmd += ["--target", target.triple]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode:
                got = "COMPILE ERROR: " + r.stderr.strip()
            elif target:
                got = run_targets.run_case(target, str(f), exe).decode()
            else:
                got = subprocess.run([exe], capture_output=True, text=True).stdout
            if got != expected:
                bad += 1
                Path(f"/tmp/fuzz_fail_{seed}.nix").write_text(src)
                print(f"MISMATCH seed {seed}\n expected: {expected!r}\n      got: {got!r}")
                if bad >= 3:
                    break
    print(f"{count} programs, {bad} mismatches")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
