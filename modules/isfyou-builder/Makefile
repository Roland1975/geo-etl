# Makefile
# Autonomous container-native QA commands for isfyou-builder (100% EN)

.DEFAULT_GOAL := help

PYTHON := python3

.PHONY: help mypy test check-q clean

# Display available Makefile targets
help:
	@echo "isfyou-builder targets:"
	@echo "  make help            Display available Makefile targets"
	@echo "  make mypy            Run mypy static type analysis"
	@echo "  make test [k=expr]   Run pytest test suite"
	@echo "  make check-q         Run QA tollgate (mypy + pytest)"
	@echo "  make clean           Remove Python, mypy and pytest caches (preserves tmp/)"

# Run mypy static type analysis
mypy:
	@$(PYTHON) -m mypy .

# Run pytest test suite (optionally filtered with k=<expr>)
test:
	@if [ -n "$(k)" ]; then \
		$(PYTHON) -m pytest tests/ -k "$(k)"; \
	else \
		$(PYTHON) -m pytest tests/; \
	fi

# Run combined QA tollgate (mypy + pytest)
check-q: mypy test

# Remove Python, mypy and pytest caches without touching staged files in tmp/
clean:
	rm -rf .mypy_cache .pytest_cache
	find . -type d -name "__pycache__" -exec rm -rf {} +
