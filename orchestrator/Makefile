# Makefile
# [ORCH-ARC-01] Autonomous orchestrator QA, budget, tree, and hygiene targets (100% EN)

.DEFAULT_GOAL := help
PYTHON := python3
PYTHONPATH := $(CURDIR)

.PHONY: help mypy test budget tree check-q clean

help:
	@echo "orchestrator targets:"
	@echo "  make help             Display available Makefile targets"
	@echo "  make mypy             Run mypy static type analysis on config, tools, and tests"
	@echo "  make test [k=expr]    Run pytest test suite (optional -k filter)"
	@echo "  make budget           Verify fractal line ceilings from config/ini/orchestrator.ini"
	@echo "  make tree             Write lightweight sorted workspace inventory to tmp/repo_tree.txt"
	@echo "  make check-q          Run combined QA tollgate (mypy + pytest)"
	@echo "  make clean            Remove mypy, pytest, and Python bytecode caches"

mypy:
	@PYTHONPATH=$(CURDIR) $(PYTHON) -m mypy --config-file mypy.ini config tools tests

test:
	@if [ -n "$(k)" ]; then \
		PYTHONPATH=$(CURDIR) $(PYTHON) -m pytest -c pytest.ini tests/ -k "$(k)"; \
	else \
		PYTHONPATH=$(CURDIR) $(PYTHON) -m pytest -c pytest.ini tests/; \
	fi

budget:
	@PYTHONPATH=$(CURDIR) $(PYTHON) -c 'import configparser, pathlib, sys; \
	cp = configparser.ConfigParser(inline_comment_prefixes=()); cp.read("config/ini/orchestrator.ini", encoding="utf-8"); \
	fl = cp["fractal_limits"]; root = pathlib.Path("."); over = []; checked = 0; \
	rules = [("config", "*.py", int(fl["max_lines_prod"])), ("tools", "*.py", int(fl["max_lines_tools"])), ("tests", "*.py", int(fl["max_lines_test"])), ("config/ini", "*.ini", int(fl["max_lines_ini"]))]; \
	conftest_cap = int(fl["max_lines_conftest"]); \
	[over.append((p.as_posix(), n, cap)) for d, pat, lim in rules for p in sorted((root / d).rglob(pat)) if "__pycache__" not in p.parts for cap in (conftest_cap if p.as_posix() == "tests/conftest.py" else lim,) for n in (len(p.read_text(encoding="utf-8").splitlines()),) if n > cap]; \
	checked = sum(1 for d, pat, _ in rules for p in (root / d).rglob(pat) if "__pycache__" not in p.parts); \
	print(f"[ORCH-ARC-01] Budget audit: {checked} files checked, {len(over)} OVER"); \
	[print(f"  OVER: {f} ({n}/{c}L)") for f, n, c in over]; \
	sys.exit(1 if over else 0)'

tree:
	@PYTHONPATH=$(CURDIR) $(PYTHON) -c 'import pathlib; root = pathlib.Path("."); \
	skip = {"data", "tmp", ".mypy_cache", ".pytest_cache", "__pycache__"}; \
	files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and not (skip & set(p.relative_to(root).parts))); \
	out = root / "tmp/repo_tree.txt"; out.parent.mkdir(parents=True, exist_ok=True); \
	out.write_text("\n".join(files) + ("\n" if files else ""), encoding="utf-8"); \
	print(f"[ORCH-ARC-01] Wrote {len(files)} paths to {out.as_posix()}")'

check-q: mypy test

clean:
	rm -rf .mypy_cache .pytest_cache
	find config tools tests -type d -name "__pycache__" -exec rm -rf {} +
