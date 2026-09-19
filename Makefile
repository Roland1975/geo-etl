# VERSION ID: MK27C
.PHONY: test

test:
	@echo "=================================================="
	@echo "🔍 [GLOBAL-ARC-24] RUNNING MYPY STATIC ANALYSIS..."
	@echo "=================================================="
	docker exec -it geo-etl python -m mypy core steps tests tools main.py
	@echo "=================================================="
	@echo "🧪 RUNNING PYTEST DYNAMIC TESTS..."
	@echo "=================================================="
	docker exec -it geo-etl python -m pytest -W ignore::DeprecationWarning