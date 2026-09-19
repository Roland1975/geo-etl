# VERSION ID: MK27D
.PHONY: test

test:
	@if [ -f /.dockerenv ]; then \
		echo "=================================================="; \
		echo "🐳 RUNNING INSIDE DEV CONTAINER"; \
		echo "=================================================="; \
		echo "🔍 [GLOBAL-ARC-24] RUNNING MYPY STATIC ANALYSIS..."; \
		python -m mypy core steps tests tools main.py && \
		echo "==================================================" && \
		echo "🧪 RUNNING PYTEST DYNAMIC TESTS..."; \
		python -m pytest -W ignore::DeprecationWarning; \
	else \
		echo "=================================================="; \
		echo "💻 RUNNING FROM HOST"; \
		echo "=================================================="; \
		echo "🔍 [GLOBAL-ARC-24] RUNNING MYPY STATIC ANALYSIS..."; \
		docker exec -it geo-etl python -m mypy core steps tests tools main.py && \
		echo "==================================================" && \
		echo "🧪 RUNNING PYTEST DYNAMIC TESTS..."; \
		docker exec -it geo-etl python -m pytest -W ignore::DeprecationWarning; \
	fi