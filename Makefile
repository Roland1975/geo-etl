# Makefile
# VERSION ID: MAK41

# ==========================================
# CIBLES DE TESTS (Tollgate CI/CD)
# ==========================================
# Exécute l'analyse statique Mypy puis les tests dynamiques Pytest.
# 
# Usage : 
#   make test
# ==========================================

# Environment detection (Host vs Container)
DOCKER_ENV := $(wildcard /.dockerenv)

test:
	@echo "=================================================="
ifeq ($(DOCKER_ENV),)
	@echo "🐳 RUNNING FROM HOST (DOCKER EXEC)..."
	@echo "=================================================="
	@echo "🔍 [GLOBAL-ARC-24] RUNNING MYPY STATIC ANALYSIS..."
	docker exec -it geo-etl python -m mypy core steps tests main.py
	@echo "🧪 RUNNING PYTEST TEST SUITE..."
	docker exec -it geo-etl pytest tests/ 
else
	@echo "📦 RUNNING INSIDE DEV CONTAINER (DIRECT EXEC)..."
	@echo "=================================================="
	@echo "🔍 [GLOBAL-ARC-24] RUNNING MYPY STATIC ANALYSIS..."
	python -m mypy core steps tests main.py
	@echo "🧪 RUNNING PYTEST TEST SUITE..."
	pytest tests/ 
endif

# ==========================================
# CIBLES D'EXPORT (Codebase Audit)
# ==========================================
# Concatène la codebase dans un fichier texte unique versionné dans data/.
# Nécessite de passer la version via la variable système 'v'.
# 
# Usage : 
#   make export v=v0.40
# ==========================================
export:
	@if [ -z "$(v)" ]; then \
		echo "❌ Erreur : La variable de version 'v' n'est pas définie."; \
		echo "💡 Usage : make export v=v0.xx"; \
		exit 1; \
	fi
	@chmod +x tools/export_codebase.py
	@python tools/export_codebase.py $(v)