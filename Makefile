# Makefile
# VERSION ID: MKF32

# ==========================================
# CIBLES DE TESTS (Tollgate CI/CD)
# ==========================================
# Exécute l'analyse statique Mypy puis les tests dynamiques Pytest.
# 
# Usage : 
#   make test
# ==========================================
test:
	@echo "=================================================="
	@echo "🐳 RUNNING INSIDE DEV CONTAINER"
	@echo "=================================================="
	@echo "🔍 [GLOBAL-ARC-24] RUNNING MYPY STATIC ANALYSIS..."
	docker exec -it geo-etl python -m mypy core steps tests tools main.py
	@echo "=================================================="
	@echo "🧪 RUNNING PYTEST DYNAMIC TESTS..."
	docker exec -it geo-etl python -m pytest -v -W ignore::DeprecationWarning

# ==========================================
# CIBLES D'EXPORT (Codebase Audit)
# ==========================================
# Concatène la codebase dans un fichier texte unique versionné dans data/.
# Nécessite de passer la version via la variable système 'v'.
# 
# Usage : 
#   make export v=v0.32
# ==========================================
export:
	@if [ -z "$(v)" ]; then \
		echo "❌ Erreur : La variable de version 'v' n'est pas définie."; \
		echo "💡 Usage : make export v=v0.32"; \
		exit 1; \
	fi
	@chmod +x tools/export_codebase.sh
	@./tools/export_codebase.sh $(v)