# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""The `nix` command line: new, build, run, test, fmt, add, ... ."""
import argparse
import difflib
import os
import sys
from pathlib import Path

from nixc.errors import NixError
from nixc.version import EDITIONS, NIX_VERSION
from nixfmt import FormatError, format_source

from . import lock as lockfile
from . import manifest as mf
from . import scaffold
from .project import BuildError, Project, human, run_program, status
from .registry import Registry, RegistryError, default_registry, make_archive
from .semver import Req, Version, VersionError
from .tester import run_tests

SKIP_DIRS = {"target", ".git", "node_modules"}


def die(msg, code=1):
    print(f"error: {msg}", file=sys.stderr)
    return code


def open_project(args):
    root = mf.find_root(args.dir or ".")
    return Project(root, args.registry, target=getattr(args, "target", None))


# ---- commands ------------------------------------------------------------
def cmd_new(args):
    name = args.name
    target = Path(args.dir or ".") / name
    if target.exists():
        return die(f"destination '{target}' already exists")
    scaffold.create(target, name, args.lib)
    status("Created", f"{'library' if args.lib else 'binary (application)'} package `{name}` at {target}")
    return 0


def cmd_init(args):
    root = Path(args.dir or ".").resolve()
    name = (args.name or root.name).lower().replace("-", "_")
    scaffold.create(root, name, args.lib)
    status("Created", f"{'library' if args.lib else 'binary (application)'} package `{name}`")
    return 0


def cmd_build(args):
    proj = open_project(args)
    plan = proj.plan(locked=args.locked)
    proj.build(plan, args.bin, args.asm, args.verbose)
    return 0


def cmd_check(args):
    proj = open_project(args)
    proj.check(proj.plan(locked=args.locked))
    return 0


def cmd_run(args):
    proj = open_project(args)
    plan = proj.plan(locked=args.locked)
    bins = proj.targets(args.bin)
    if not bins:
        return die("this package has no binary to run (no src/main.nix)")
    if len(bins) > 1 and not args.bin:
        return die("several binaries: choose one with --bin (" + ", ".join(n for n, _ in bins) + ")")
    built = proj.build(plan, bins[0][0])
    status("Running", str(built[0][1].relative_to(proj.root)))
    if proj.triple.arch != "x86_64" or proj.triple.os != "linux":
        from nixc.driver import run_executable
        return run_executable(built[0][1], proj.triple)
    return run_program(built[0][1], args.args)


def cmd_test(args):
    proj = open_project(args)
    plan = proj.plan(locked=args.locked, dev=True)
    return run_tests(proj, plan, args.filter, args.update)


def cmd_clean(args):
    open_project(args).clean()
    return 0


def cmd_add(args):
    proj = open_project(args)
    name, _, req = args.package.partition("@")
    if not mf.NAME_RE.match(name):
        return die(f"invalid package name '{name}'")
    if args.path:
        spec = f'{{ path = "{args.path}" }}'
    else:
        if not req:
            versions = proj.registry.versions(name)
            if not versions:
                return die(f"package '{name}' was not found in the registry ({proj.registry.location})")
            req = "^" + str(max((Version(v["version"]) for v in versions
                                 if not Version(v["version"]).pre), default=Version(versions[-1]["version"])))
        try:
            Req(req)
        except (VersionError, AttributeError):
            return die(f"invalid version requirement '{req}'")
        spec = f'"{req}"'
    path = proj.root / mf.MANIFEST
    backup = path.read_text(encoding="utf-8")
    mf.edit_dependency(proj.root, name, spec, args.dev)
    try:
        proj = Project(proj.root, args.registry)
        proj.plan(update={name})
    except Exception:
        path.write_text(backup, encoding="utf-8")
        raise
    status("Adding", f"{name} {req or args.path} to {'dev-' if args.dev else ''}dependencies")
    return 0


def cmd_remove(args):
    proj = open_project(args)
    removed = mf.edit_dependency(proj.root, args.package, None, False)
    removed = mf.edit_dependency(proj.root, args.package, None, True) or removed
    if not removed:
        return die(f"'{args.package}' is not a dependency of {proj.manifest.name}")
    Project(proj.root, args.registry).plan()
    status("Removing", args.package)
    return 0


def cmd_update(args):
    proj = open_project(args)
    plan = proj.plan(update=set(args.packages) or {"*"})
    status("Updated", f"{len(plan.pkgs) - 1} package(s)")
    return 0


def cmd_tree(args):
    proj = open_project(args)
    plan = proj.plan(dev=True, quiet=True)
    seen = set()

    def label(n):
        p = plan.pkgs[n]
        extra = {"root": "", "path": f" ({os.path.relpath(p.root, proj.root)})", "registry": " (registry)"}[p.source]
        return f"{n} v{p.version}{extra}"

    def walk(n, prefix):
        deps = sorted(plan.pkgs[n].deps)
        for i, d in enumerate(deps):
            last = i == len(deps) - 1
            again = d in seen
            print(prefix + ("└── " if last else "├── ") + label(d) + (" (*)" if again else ""))
            if not again:
                seen.add(d)
                walk(d, prefix + ("    " if last else "│   "))
    print(label(proj.manifest.name))
    walk(proj.manifest.name, "")
    return 0


def cmd_package(args):
    proj = open_project(args)
    proj.check(proj.plan(quiet=True))
    data, checksum = make_archive(proj.manifest)
    out = proj.target / "package" / f"{proj.manifest.name}-{proj.manifest.version}.nixpkg"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    status("Packaged", f"{out.relative_to(proj.root)} ({human(len(data))}, sha256 {checksum[:16]}...)")
    return 0


def cmd_publish(args):
    proj = open_project(args)
    proj.check(proj.plan(quiet=True))
    reg = Registry(args.registry or default_registry())
    checksum = reg.publish(proj.manifest)
    status("Published", f"{proj.manifest.name} v{proj.manifest.version} to {reg.location} (sha256 {checksum[:16]}...)")
    return 0


def cmd_search(args):
    reg = Registry(args.registry or default_registry())
    for n in reg.names():
        if not args.query or args.query in n:
            vs = sorted((Version(v["version"]) for v in reg.versions(n)))
            print(f"{n} = \"{vs[-1]}\"" + (f"    ({len(vs)} versions)" if len(vs) > 1 else ""))
    return 0


def cmd_info(args):
    proj = open_project(args)
    m = proj.manifest
    print(f"name:        {m.name}\nversion:     {m.version}\nedition:     {m.edition}\n"
          f"license:     {m.license or '-'}\nroot:        {proj.root}\n"
          f"binaries:    {', '.join(n for n, _ in m.bins()) or '-'}\n"
          f"library:     {'yes' if m.is_lib() else 'no'}\n"
          f"registry:    {proj.registry.location}")
    return 0


def collect(paths):
    files = []
    for p in map(Path, paths):
        if p.is_dir():
            for f in sorted(p.rglob("*.nix")):
                if not (SKIP_DIRS & set(f.relative_to(p).parts)):
                    files.append(f)
        elif p.suffix == ".nix" and p.is_file():
            files.append(p)
        else:
            raise BuildError(f"not a .nix file or directory: {p}")
    return files


def cmd_fmt(args):
    if args.paths == ["-"]:
        sys.stdout.write(format_source(sys.stdin.read()))
        return 0
    paths = args.paths
    if not paths:
        try:
            root = mf.find_root(args.dir or ".")
            paths = [str(root / d) for d in ("src", "tests", "examples") if (root / d).is_dir()]
        except mf.ManifestError:
            paths = ["."]
    files = collect(paths)
    changed = failed = 0
    for f in files:
        text = f.read_text(encoding="utf-8")
        try:
            new = format_source(text)
        except FormatError as e:
            print(f"error: {f}: {e}", file=sys.stderr)
            failed += 1
            continue
        if new == text:
            continue
        changed += 1
        if args.diff or args.check:
            if args.diff:
                sys.stdout.writelines(difflib.unified_diff(
                    text.splitlines(True), new.splitlines(True), str(f), str(f) + " (formatted)"))
            else:
                print(f"would reformat {f}")
        else:
            f.write_text(new, encoding="utf-8", newline="\n")
            print(f"formatted {f}", file=sys.stderr)
    verb = "would change" if (args.check or args.diff) else "changed"
    print(f"{len(files)} file(s) checked, {changed} {verb}" + (f", {failed} failed" if failed else ""),
          file=sys.stderr)
    return 1 if failed or (changed and args.check) else 0


# ---- argument parsing -------------------------------------------------------
def build_parser():
    ap = argparse.ArgumentParser(prog="nix", description=f"NIX project tool ({NIX_VERSION})")
    ap.add_argument("-C", dest="dir", metavar="DIR", help="run as if started in DIR")
    ap.add_argument("--registry", help="registry directory or URL (default: $NIX_REGISTRY or ~/.nix/registry)")
    ap.add_argument("--version", action="version", version=NIX_VERSION)
    sub = ap.add_subparsers(dest="command", metavar="COMMAND")

    def add(name, fn, help):
        p = sub.add_parser(name, help=help)
        p.set_defaults(fn=fn)
        return p

    p = add("new", cmd_new, "create a new project in a new directory")
    p.add_argument("name")
    p.add_argument("--lib", action="store_true", help="create a library instead of a program")
    p = add("init", cmd_init, "create a project in the current directory")
    p.add_argument("name", nargs="?")
    p.add_argument("--lib", action="store_true")
    for name, fn, hlp in (("build", cmd_build, "compile the project"),
                          ("check", cmd_check, "type-check without writing output"),
                          ("run", cmd_run, "build and run the program")):
        p = add(name, fn, hlp)
        p.add_argument("--locked", action="store_true", help="fail if nix.lock needs changes")
        p.add_argument("--target", metavar="TRIPLE", help="compile for another target (see nixc --list-targets)")
        if name != "check":
            p.add_argument("--bin", help="select a binary")
        if name == "build":
            p.add_argument("--asm", action="store_true", help="also write target/bin/<name>.s")
            p.add_argument("-v", "--verbose", action="store_true")
        if name == "run":
            p.add_argument("args", nargs="*", help="arguments for the program (after --)")
    p = add("test", cmd_test, "run the programs in tests/")
    p.add_argument("filter", nargs="?")
    p.add_argument("--locked", action="store_true")
    p.add_argument("--update", action="store_true", help="rewrite tests/*.out with the current output")
    add("clean", cmd_clean, "remove the target directory")
    p = add("fmt", cmd_fmt, "format NIX source files")
    p.add_argument("paths", nargs="*", help="files or directories ('-' = stdin); default: src tests examples")
    p.add_argument("--check", action="store_true", help="exit with status 1 if anything would change")
    p.add_argument("--diff", action="store_true", help="print the changes instead of writing")
    p = add("add", cmd_add, "add a dependency")
    p.add_argument("package", help="NAME or NAME@REQUIREMENT")
    p.add_argument("--path", help="use a local package directory")
    p.add_argument("--dev", action="store_true", help="add as dev-dependency")
    p = add("remove", cmd_remove, "remove a dependency")
    p.add_argument("package")
    p = add("update", cmd_update, "update dependencies to the newest allowed versions")
    p.add_argument("packages", nargs="*")
    add("tree", cmd_tree, "show the dependency tree")
    add("package", cmd_package, "create target/package/<name>-<version>.nixpkg")
    add("publish", cmd_publish, "publish the package to the registry")
    p = add("search", cmd_search, "list packages in the registry")
    p.add_argument("query", nargs="?")
    add("info", cmd_info, "show project information")
    return ap


def main(argv=None):
    ap = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--" in argv:                       # nix run -- args
        i = argv.index("--")
        argv, trailing = argv[:i], argv[i + 1:]
    else:
        trailing = []
    args = ap.parse_args(argv)
    if not getattr(args, "fn", None):
        ap.print_help()
        return 2
    if args.command == "run":
        args.args = list(args.args) + trailing
    elif trailing:
        return die("unexpected arguments after '--'")
    try:
        return args.fn(args)
    except (mf.ManifestError, BuildError, RegistryError) as e:
        return die(str(e))
    except NixError as e:
        print(e, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
