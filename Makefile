# Makefile
# VERSION ID: MAK01

# Environment detection (Host vs Container)
DOCKER_ENV := $(wildcard /.dockerenv)

# ==========================================
# CIBLES D'EXÉCUTION (Pipeline)
# ==========================================
# Exécute le pipeline ETL principal.
# 
# Usage : 
#   make etl
# ==========================================
etl:
	@echo "=================================================="
ifeq ($(DOCKER_ENV),)
	@echo "🐳 RUNNING FROM HOST (DOCKER EXEC)..."
	@echo "=================================================="
	docker exec -it geo-etl python main.py
else
	@echo "📦 RUNNING INSIDE DEV CONTAINER (DIRECT EXEC)..."
	@echo "=================================================="
	python main.py
endif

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
# CIBLES DE DOCUMENTATION (HTML)
# ==========================================
# Génère la documentation statique HTML à partir des YAML d'une Time Capsule.
# Nécessite de passer la version via 'v' et le répertoire du Run via 'r'.
# 
# Usage : 
#   make doc v=vX.XX r=data/runs/ISO_XXXXXX
# ==========================================
doc:
	@if [ -z "$(v)" ] || [ -z "$(r)" ]; then \
		echo "❌ Erreur : Les variables 'v' (version) et 'r' (run_dir) sont requises."; \
		echo "💡 Usage : make doc v=vX.XX r=data/runs/ISO_XXXXXX"; \
		exit 1; \
	fi
	@python tools/generate_docs.py $(v) --run-dir $(r)

# ==========================================
# CIBLES D'EXPORT (Codebase Audit)
# ==========================================
# Concatène la codebase dans un fichier texte unique versionné dans data/.
# Nécessite de passer la version via la variable système 'v'.
# 
# Usage : 
#   make export v=vX.XX
# ==========================================
export:
	@if [ -z "$(v)" ]; then \
		echo "❌ Erreur : La variable de version 'v' n'est pas définie."; \
		echo "💡 Usage : make export v=vX.XX"; \
		exit 1; \
	fi
	@chmod +x tools/export_codebase.py
	@python tools/export_codebase.py $(v)

# ==========================================
# CIBLES DE PUBLICATION (Release)
# ==========================================
# Automatise le flux Git (add, commit, tag, push).
# Nécessite un message 'm' et un tag 'v'.
# 
# Usage : 
#   make release m="feat: ma nouvelle feature" v=vX.XX
# ==========================================
release:
	@if [ -z "$(m)" ] || [ -z "$(v)" ]; then \
		echo "❌ Erreur : Les variables 'm' (message) et 'v' (version) sont requises."; \
		echo "💡 Usage : make release m=\"feat: message\" v=vX.XX"; \
		exit 1; \
	fi
	@chmod +x tools/release.sh
	@./tools/release.sh "$(m)" "$(v)"

# ==========================================
# CIBLES DE NETTOYAGE
# ==========================================
# Purge les caches locaux et les artefacts de compilation.
# 
# Usage : 
#   make clean
# ==========================================
clean:
	@echo "=================================================="
	@echo "🧹 NETTOYAGE DES CACHES ET ARTEFACTS..."
	@echo "=================================================="
	rm -rf .mypy_cache .pytest_cache
	find . -type d -name "__pycache__" -exec rm -rf {} +
	@echo "✅ Environnement nettoyé."