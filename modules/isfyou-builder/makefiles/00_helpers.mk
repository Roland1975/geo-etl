# makefiles/00_helpers.mk
# [BUILDER-DEVEX-01] Autonomous container-native QA and helper targets (100% EN)

.PHONY: help check-q mypy test tree clean

# Purpose: Display grouped Makefile command reference for isfyou-builder
help:
	@echo "isfyou-builder targets:"
	@echo "  make help                          Display available Makefile targets"
	@echo "  make build-public [json=0|1]       Build public EN portal into data/isfyou-builder/dist/public/"
	@echo "  make build-datarade [json=0|1]     Build Datarade editorial kit into data/isfyou-builder/dist/datarade/"
	@echo "  make build-all [json=0|1]          Build all active portal targets into data/isfyou-builder/dist/"
	@echo "  make audit-public [src=dir]        Audit dist/public/ IP, content, and links without rsync"
	@echo "  make publish-public [apply=0|1]    Audit and rsync dist/public/ to isfyou-site (apply=0 dry-run default)"
	@echo "  make mypy                          Run mypy static type analysis"
	@echo "  make test [k=expr]                 Run pytest test suite"
	@echo "  make check-q                       Run QA tollgate (mypy + pytest)"
	@echo "  make tree                          Generate deterministic module tree into tmp/repo_tree.txt"
	@echo "  make clean                         Remove Python, mypy and pytest caches (preserves staged artifacts)"

# Purpose: Run mypy static type analysis across builder packages
mypy:
	@$(PYTHON) -m mypy .

# Purpose: Run pytest test suite (optionally filtered with k=<expr>)
test:
	@if [ -n "$(k)" ]; then \
		$(PYTHON) -m pytest tests/ -k "$(k)"; \
	else \
		$(PYTHON) -m pytest tests/; \
	fi

# Purpose: Run combined QA tollgate (mypy + pytest)
check-q: mypy test

# Purpose: Generate deterministic module tree into tmp/repo_tree.txt
tree:
	@mkdir -p tmp && $(PYTHON) -c "import os; skip={'.git','__pycache__','.mypy_cache','.pytest_cache','tmp','dist','.venv'}; out=[]; [out.append(os.path.relpath(os.path.join(r,f),'.')) for r,ds,fs in os.walk('.') if ds.__setitem__(slice(None),sorted(d for d in ds if d not in skip)) is None for f in sorted(fs)]; open('tmp/repo_tree.txt','w',encoding='utf-8').write(chr(10).join(sorted(out))+chr(10)); print(f'✅ [TREE] tmp/repo_tree.txt ({len(out)} files)')"

# Purpose: Clean Python, mypy and pytest caches without touching staged files
clean:
	rm -rf .mypy_cache .pytest_cache
	find config core tools tests -type d -name "__pycache__" -exec rm -rf {} +
