@rem SPDX-License-Identifier: GPL-3.0-or-later
@rem Copyright (C) 2026 The NIX Authors
@echo off
rem Launcher for the NIX language server (cmd.exe / PowerShell)
where py >nul 2>nul && (py -3 "%~dp0nixls" %*) || (python "%~dp0nixls" %*)
