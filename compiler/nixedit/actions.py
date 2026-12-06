# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
"""Build / run / shell actions used by the editor.  Pure functions that
return text lines, so they work in any terminal and can be tested."""
import os
import shutil
import subprocess
from pathlib import Path

from nixc.driver import compile_program
from nixc.errors import NixError
from nixfmt import FormatError, format_source


def exe_path(src):
    return str(Path(src).with_suffix(".elf" if os.name == "nt" else ""))


def build(src):
    """Compile `src`.  Returns (ok, output_lines, exe_path, error_line)."""
    try:
        cg = compile_program(src)
        image, asm, _ = cg.build()
    except NixError as e:
        same = Path(e.filename).resolve() == Path(src).resolve()
        return False, [str(e)], None, (e.line if same and e.line else None)
    out = exe_path(src)
    Path(out).write_bytes(image)
    try:
        os.chmod(out, 0o755)
    except OSError:
        pass
    return True, [f"built {out}: {len(image)} bytes, {len(asm.code)} bytes of machine code"], out, None


def assembly(src):
    try:
        return compile_program(src).assembly_text().splitlines()
    except NixError as e:
        return [str(e)]


def _linux_command(exe):
    if os.name != "nt":
        return [str(Path(exe).resolve())]
    path = subprocess.check_output(["wsl", "wslpath", "-a", str(Path(exe).resolve())],
                                   text=True).strip()
    return ["wsl", path]


def run(exe, timeout=10):
    """Run a built program and return its output lines plus the exit code."""
    try:
        cmd = _linux_command(exe)
        p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=timeout, errors="replace")
    except subprocess.TimeoutExpired:
        return [f"-- timed out after {timeout}s"]
    except (OSError, subprocess.CalledProcessError):
        return ["-- cannot run: NIX builds Linux ELF programs (on Windows install WSL)"]
    lines = (p.stdout + p.stderr).splitlines()
    return lines + [f"-- exit code {p.returncode}"]


def shell_command(cmd, cwd=None):
    """Run `cmd` in the system shell: PowerShell/cmd on Windows, sh elsewhere."""
    if os.name == "nt":
        ps = shutil.which("pwsh") or shutil.which("powershell")
        argv = [ps, "-NoProfile", "-Command", cmd] if ps else ["cmd", "/c", cmd]
        kw = {}
    else:
        argv, kw = cmd, {"shell": True}
    try:
        p = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=60, errors="replace", **kw)
    except subprocess.TimeoutExpired:
        return ["-- timed out after 60s"]
    except OSError as e:
        return [f"-- {e}"]
    return (p.stdout + p.stderr).splitlines() + [f"-- exit code {p.returncode}"]


def project_root(path):
    """Directory of the `nix.toml` project containing `path`, or None."""
    from nixpkg import manifest as mf
    try:
        return mf.find_root(Path(path).resolve().parent)
    except mf.ManifestError:
        return None


def build_project(root, src):
    """Build the whole project like `nix build`.  Returns the same tuple as `build`."""
    import contextlib
    import io

    from nixpkg.manifest import ManifestError
    from nixpkg.project import BuildError, Project
    from nixpkg.registry import RegistryError

    log = io.StringIO()
    try:
        with contextlib.redirect_stderr(log):
            proj = Project(root)
            built = proj.build(proj.plan())
    except NixError as e:
        same = Path(e.filename).resolve() == Path(src).resolve()
        lines = [l for l in log.getvalue().splitlines() if l.strip()] + [str(e)]
        return False, lines, None, (e.line if same and e.line else None)
    except (BuildError, ManifestError, RegistryError) as e:
        return False, [f"error: {e}"], None, None
    lines = [l.strip() for l in log.getvalue().splitlines() if l.strip()]
    return True, lines, (str(built[0][1]) if built else None), None


def format_text(text):
    """-> (formatted text, error message or None)."""
    try:
        return format_source(text), None
    except FormatError as e:
        return text, str(e)
