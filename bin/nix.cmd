@rem SPDX-License-Identifier: GPL-3.0-or-later
@rem Copyright (C) 2026 The NIX Authors
@echo off
rem Launcher for the nix project tool (cmd.exe / PowerShell)
where py >nul 2>nul && (py -3 "%~dp0nix" %*) || (python "%~dp0nix" %*)
