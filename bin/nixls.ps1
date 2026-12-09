# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
# Launcher for the NIX language server (PowerShell).
$py = if (Get-Command py -ErrorAction SilentlyContinue) { 'py' } else { 'python' }
$extra = if ($py -eq 'py') { @('-3') } else { @() }
& $py @extra (Join-Path $PSScriptRoot 'nixls') @args
exit $LASTEXITCODE
