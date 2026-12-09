# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The NIX Authors
# NIX build helpers.  NIX needs only Python 3 - no C compiler, assembler or linker.
PYTHON ?= python3
PREFIX ?= /usr/local

test:
	sh tests/run_tests.sh
	PYTHONDONTWRITEBYTECODE=1 $(PYTHON) -m unittest tests.test_editor tests.test_fmt tests.test_nixpkg tests.test_lsp tests.test_targets

vsix:
	$(PYTHON) editors/vscode/build_vsix.py dist

fmt:
	$(PYTHON) bin/nix fmt examples libix tests/cases

examples:
	@for f in examples/*.nix; do \
	    echo "== $$f"; $(PYTHON) bin/nixc --run $$f -o /tmp/nix-example || exit 1; \
	done

edit:
	$(PYTHON) bin/nixedit

clean:
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
	rm -f examples/*.elf

install:
	install -d $(PREFIX)/share/nix $(PREFIX)/bin
	cp -r compiler libix bin assets $(PREFIX)/share/nix/
	ln -sf $(PREFIX)/share/nix/bin/nixc $(PREFIX)/bin/nixc
	ln -sf $(PREFIX)/share/nix/bin/nixedit $(PREFIX)/bin/nixedit
	ln -sf $(PREFIX)/share/nix/bin/nix $(PREFIX)/bin/nix
	ln -sf $(PREFIX)/share/nix/bin/nixls $(PREFIX)/bin/nixls

.PHONY: test fmt examples vsix edit clean install
