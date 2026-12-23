# Makefile
# [ORCH-ARC-01] Autonomous orchestrator QA, budget, tree, and hygiene targets (100% EN)

.DEFAULT_GOAL := help
PYTHON := python3
PYTHONPATH := $(CURDIR)

.PHONY: help mypy test sync-headers budget tree check-q clean

help:
	@echo "orchestrator targets:"
	@echo "  make help             Display available Makefile targets"
	@echo "  make mypy             Run mypy static type analysis on config, tools, and tests"
	@echo "  make test [k=expr]    Run pytest test suite (optional -k filter)"
	@echo "  make sync-headers     Realign 1-line relative-path headers (fast --no-tree mode)"
	@echo "  make budget           Verify fractal line ceilings and mixin def budgets"
	@echo "  make tree             Generate AST-summarized workspace inventory in tmp/repo_tree.txt"
	@echo "  make check-q          Run combined QA tollgate (budget + mypy + pytest)"
	@echo "  make clean            Remove mypy, pytest, and Python bytecode caches"

mypy:
	@PYTHONPATH=$(CURDIR) $(PYTHON) -m mypy --config-file mypy.ini config tools tests

test:
	@if [ -n "$(k)" ]; then \
		PYTHONPATH=$(CURDIR) $(PYTHON) -m pytest -c pytest.ini tests/ -k "$(k)"; \
	else \
		PYTHONPATH=$(CURDIR) $(PYTHON) -m pytest -c pytest.ini tests/; \
	fi

sync-headers:
	@PYTHONPATH=$(CURDIR) $(PYTHON) tools/sync_headers.py --no-tree

budget:
	@PYTHONPATH=$(CURDIR) $(PYTHON) tools/export_codebase.py --budget

tree:
	@PYTHONPATH=$(CURDIR) $(PYTHON) tools/export_codebase.py --tree-only

check-q: budget mypy test

clean:
	rm -rf .mypy_cache .pytest_cache
	find config tools tests -type d -name "__pycache__" -exec rm -rf {} +
