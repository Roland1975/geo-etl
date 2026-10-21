# Makefile
# VERSION ID: 24

# Détection de l'environnement (Hôte vs DevContainer)
DOCKER_ENV := $(wildcard /.dockerenv)

ifeq ($(DOCKER_ENV),)
	# --- MODE HÔTE ---
	EXEC_PY := docker exec -it geo-etl python
	EXEC_PY_HEADLESS := docker exec -i geo-etl python
	EXEC_SH := docker exec -it geo-etl bash -c
	COMPOSE := docker compose
	ROOT_DIR := $(PWD)
else
	# --- MODE DEVCONTAINER (Docker-outside-of-Docker) ---
	EXEC_PY := python
	EXEC_PY_HEADLESS := python
	EXEC_SH := bash -c
	# Redirection intelligente de Compose vers le chemin de l'hôte pour la résolution des volumes
	COMPOSE := docker compose --project-directory $(HOST_PWD) -f /app/docker-compose.yml
	ROOT_DIR := $(HOST_PWD)
endif

# ==========================================
# EXECUTION TARGETS (Pipeline)
# ==========================================
etl:
	@echo "=================================================="
	@echo "🚀 RUNNING GEO ETL PIPELINE..."
	@echo "=================================================="
	@$(EXEC_PY) main.py

# ==========================================
# DEVEX CLI & QA TOOLS
# ==========================================
activate:
	@if [ -z "$(aliases)" ]; then echo "❌ Usage : make activate aliases=\"0-61\" [toi=...] [dataset=...]"; exit 1; fi
	@CMD="python tools/toggle_aliases.py --aliases \"$(aliases)\""; \
	if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
	if [ -n "$(dataset)" ]; then CMD="$$CMD --dataset \"$(dataset)\""; fi; \
	$(EXEC_SH) "$$CMD"

# ==============================================================================
# [TOOL-DEVEX-02] QA Viewer: Instant Visual Debugging (H3 / GeoJSON)
# ==============================================================================
view:
	@if [ -n "$(h3)" ]; then \
		$(EXEC_SH) "python tools/qa_viewer.py --h3 \"$(h3)\""; \
	elif [ -n "$(geojson)" ]; then \
		$(EXEC_SH) "python tools/qa_viewer.py --geojson '$(subst ",\",$(geojson))'"; \
	else \
		echo "❌ Usage: make view h3=\"XXX\" or make view geojson='{...}'"; exit 1; \
	fi

# ==============================================================================
# [TOOL-DEVEX-04] Automated Nightly Headless Auditor & Night Inbox (cron-safe)
# Usage (Prod) : make night-audit
# Usage (Test) : make night-audit missions="mission_1" model="gemini-3.8-flash-low" effort="low"
# ==============================================================================
night-audit:
	@echo "=================================================="
	@echo "🌙 RUNNING HEADLESS NIGHT AUDITOR (AGY CLI)..."
	@echo "=================================================="
	@$(EXEC_PY_HEADLESS) tools/night_auditor.py \
		$(if $(run),--run-dir "$(run)",) \
		$(if $(missions),--missions "$(missions)",) \
		$(if $(model),--model "$(model)",) \
		$(if $(effort),--effort "$(effort)",)

# ==========================================
# INFRASTRUCTURE PREPARATION (Data Lake)
# ==========================================
# 🌍 COMMAND: make fetch-overture
#
# DYNAMIQUE DE TÉLÉCHARGEMENT OVERTURE MAPS
# ------------------------------------------------------------------------------
# 1. Mode par défaut (Targeted Data Mart)
#    make fetch-overture
#    -> Lit l'INI. Télécharge le dataset par défaut avec les schémas actifs.
#
# 2. Surcharge du Dataset (Changer de zone à la volée)
#    make fetch-overture dataset=hainaut
#    -> Ignore le dataset de l'INI. Télécharge "hainaut" (schémas actifs INI).
#
# 3. Mode Data Lake Exhaustif (Surcharge des schémas)
#    make fetch-overture all=1
#    -> Ignore les booléens de l'INI. Télécharge les 17 schémas Overture existants.
#
# 4. Mode Combiné (Dataset spécifique + Data Lake)
#    make fetch-overture dataset=belgium all=1
#    -> Télécharge l'intégralité des 17 schémas Overture pour toute la Belgique.
# ------------------------------------------------------------------------------
fetch-overture:
	@echo "=================================================="
	@echo "🌍 FETCHING OVERTURE MAPS DATA..."
	@echo "=================================================="
	@CMD="python tools/fetch_overture.py"; \
	if [ -n "$(dataset)" ]; then CMD="$$CMD --dataset \"$(dataset)\""; fi; \
	if [ -n "$(all)" ]; then CMD="$$CMD --all"; fi; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Overture data fetched successfully."

# ==============================================================================
# [TOOL-DEVEX-03] & [TOOL-AUDIT-00] Raw Overture Data Lake Schema & Samples Auditor
# Usage (All datasets in active INI release) : make audit-overture
# Usage (Targeted release / dataset / limit) : make audit-overture release=2026-10-15.0 dataset=uccle_churchill samples=3
# ==============================================================================
audit-overture:
	@echo "=================================================="
	@echo "🔍 AUDITING RAW OVERTURE DATA LAKE PARQUETS..."
	@echo "=================================================="
	@CMD="python tools/audit_overture.py"; \
	if [ -n "$(release)" ]; then CMD="$$CMD --release \"$(release)\""; fi; \
	if [ -n "$(dataset)" ]; then CMD="$$CMD --dataset \"$(dataset)\""; fi; \
	if [ -n "$(samples)" ]; then CMD="$$CMD --samples \"$(samples)\""; fi; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Overture Data Lake audit complete."

prep-transit:
	@echo "=================================================="
	@echo "🚌 BUILDING TRANSIT BASELINE..."
	@echo "=================================================="
	@$(EXEC_SH) "python tools/build_transit_baseline.py 2>&1 | tee data/prep_transit.log"
	@echo "✅ Transit Baseline ready. Logs saved to data/prep_transit.log."

# ==========================================
# VALHALLA TARGETS (Phase 2 - Graph Build)
# ==========================================
check-valhalla:
	@echo "=================================================="
	@echo "🔍 CHECKING VALHALLA PREREQUISITES..."
	@echo "=================================================="
	@$(EXEC_PY) -c "import sys; from config.settings import CONFIG; from pathlib import Path; pbf=Path(str(CONFIG['alias_routing.osm_pbf_path'])) if 'alias_routing.osm_pbf_path' in CONFIG else Path('data/in/osm/2026-09-09/belgium.osm.pbf'); gtfs=Path(str(CONFIG['global.gtfs_base_dir'])); err_pbf = not pbf.exists(); err_gtfs = not gtfs.exists(); print('Checking OSM PBF...'); print(f'❌ Error: OSM PBF missing at {pbf}') if err_pbf else None; print('Checking GTFS base...'); print(f'❌ Error: GTFS folder missing at {gtfs}') if err_gtfs else None; sys.exit(1 if (err_pbf or err_gtfs) else 0)"
	@echo "✅ Compilation prerequisites OK."

clean-valhalla:
	@echo "=================================================="
	@echo "🧹 CLEANING VALHALLA CACHE (Full Wipe)..."
	@echo "=================================================="
	@docker ps -a -q --filter "name=valhalla" | xargs -r docker rm -f || true
	@docker run --rm -u root -v $(ROOT_DIR)/data:/data condaforge/miniforge3:latest bash -c "rm -rf /data/valhalla_tiles/* && mkdir -p /data/valhalla_tiles/admin_data /data/valhalla_tiles/transit_tiles /data/valhalla_tiles/timezone_data && chown -R 59999:59999 /data/valhalla_tiles && chmod -R 775 /data/valhalla_tiles"
	@echo "✅ Cache wiped and directories recreated."

build-config: check-valhalla prep-transit clean-valhalla
	@echo "=================================================="
	@echo "⚙️ [0/5] GENERATING VALHALLA CONFIGURATION..."
	@echo "=================================================="
	@bash -c "set -o pipefail; $(COMPOSE) run --rm --entrypoint bash valhalla -c 'valhalla_build_config --mjolnir-tile-dir /custom_files/valhalla_tiles --mjolnir-tile-extract /custom_files/valhalla_tiles.tar --mjolnir-timezone /custom_files/timezone_data/timezones.sqlite --mjolnir-admin /custom_files/admin_data/admins.sqlite --mjolnir-transit-dir /custom_files/transit_tiles --mjolnir-transit-feeds-dir /gtfs_feeds > /custom_files/valhalla.json' 2>&1 | tee data/valhalla_step0_config.log"

build-support: build-config
	@echo "=================================================="
	@echo "🏗 [1/5] BUILDING ADMINS AND TIMEZONES..."
	@echo "=================================================="
	@bash -c "set -o pipefail; $(COMPOSE) run --rm --entrypoint bash valhalla -c 'valhalla_build_admins -c /custom_files/valhalla.json /osm/belgium.osm.pbf && valhalla_build_timezones /custom_files/valhalla.json > /custom_files/timezone_data/timezones.sqlite' 2>&1 | tee data/valhalla_step1_support.log"

build-tiles:
	@echo "=================================================="
	@echo "🏗 [2/5] BUILDING ROAD ROUTING TILES..."
	@echo "=================================================="
	@bash -c "set -o pipefail; $(COMPOSE) run --rm --entrypoint bash valhalla -c 'valhalla_build_tiles -c /custom_files/valhalla.json /osm/belgium.osm.pbf' 2>&1 | tee data/valhalla_step2_tiles.log"

build-extract:
	@echo "=================================================="
	@echo "📦 [3/5] BUILDING INITIAL VALHALLA EXTRACT (TAR)..."
	@echo "=================================================="
	@bash -c "set -o pipefail; $(COMPOSE) run --rm -e build_tar=Force -e serve_tiles=False valhalla 2>&1 | tee data/valhalla_step3_extract.log"

build-transit:
	@echo "=================================================="
	@echo "🚌 [4/5] INGESTING & CONVERTING GTFS TRANSIT DATA..."
	@echo "=================================================="
	@bash -c "set -o pipefail; $(COMPOSE) run --rm --entrypoint bash valhalla -c 'valhalla_ingest_transit -c /custom_files/valhalla.json && valhalla_convert_transit -c /custom_files/valhalla.json' 2>&1 | tee data/valhalla_step4_transit.log"

build-extract-transit:
	@echo "=================================================="
	@echo "📦 [5/5] REBUILDING VALHALLA EXTRACT (TRANSIT DATA)..."
	@echo "=================================================="
	@bash -c "set -o pipefail; $(COMPOSE) run --rm -e build_tar=Force -e serve_tiles=False valhalla 2>&1 | tee data/valhalla_step5_extract_transit.log"

build-valhalla: build-support build-tiles build-extract build-transit build-extract-transit
	@echo "=================================================="
	@echo "✅ VALHALLA FULL BUILD COMPLETE."
	@echo "=================================================="

start-valhalla:
	@echo "=================================================="
	@echo "🚀 STARTING VALHALLA SERVER..."
	@echo "=================================================="
	@$(COMPOSE) up -d valhalla
	@echo "✅ Server started (Port 8002)."

# ==========================================
# UTILITIES & QA
# ==========================================
test:
	@echo "=================================================="
	@echo "🔍 [GLOBAL-ARC-24] RUNNING MYPY STATIC ANALYSIS..."
	@$(EXEC_PY) -m mypy core executors steps tests tools main.py
	@echo "🧪 RUNNING PYTEST TEST SUITE..."
	@if [ -n "$(k)" ]; then \
		echo "🎯 Filtrage sur le mot-clé : $(k)"; \
		$(EXEC_PY) -m pytest tests/ -k "$(k)"; \
	else \
		$(EXEC_PY) -m pytest tests/; \
	fi

doc:
	@if [ -z "$(v)" ] || [ -z "$(r)" ]; then echo "❌ Usage : make doc v=vX.XX r=data/runs/ISO_XXXXXX"; exit 1; fi
	@$(EXEC_PY) tools/generate_docs.py $(v) --run-dir $(r)

# ==============================================================================
# 📦 COMMAND: make export
#
# DYNAMIQUE D'EXPORTATION DU CONTEXTE CODEBASE POUR LLM (TOKEN ECONOMY)
# ------------------------------------------------------------------------------
# Par défaut (Mode Lean), l'exportateur optimise le budget de tokens (~35% d'économie)
# en excluant les fichiers statiques rarement modifiés :
#   - tools/templates/* (Templates Jinja2 de la Time Capsule HTML)
#   - README.md et docs/guides/* (Documentation Markdown et guides d'infrastructure)
#   - Tous les fichiers *.yaml (docs/<v>/yaml/*, config/contracts/*, config/nights_missions/*),
#     à l'exception de meta_prompt.yaml qui reste TOUJOURS injecté en [SECTION 1].
# Note : [SECTION 2: PROJECT TREE] liste toujours 100% de l'arborescence physique.
#
# CAS D'USAGE ET EXEMPLES :
#
# 1. Mode Lean par défaut (Code Python, SQL, INI, Tests — SANS les YAML ni Docs/Templates)
#    make export v=v1.10
#    -> Idéal pour 90% des sessions de développement et d'optimisation Python/DuckDB.
#
# 2. Mode SSOT YAML inclus (Code + Contrats/Specs/Pipeline YAML — SANS README.md et Guides/Templates)
#    make export v=v1.10 yaml=1
#    -> Idéal pour les sessions touchant aux contrats Parquet ou à la synchronisation YAML.
#
# 3. Mode Full Archive (100% du dépôt : Code + YAML + README.md + docs/guides/* + tools/templates/*)
#    make export v=v1.10 all=1
#    -> Idéal pour une session dédiée à la mise à jour de la documentation ou un audit complet.
#
# 4. Exclusions supplémentaires à la volée (cumulable avec le mode par défaut ou yaml=1)
#    make export v=v1.10 excl="tests/*"
#    make export v=v1.10 yaml=1 excl="tests/*,core/sql/*"
# ------------------------------------------------------------------------------
export:
	@if [ -z "$(v)" ]; then echo "❌ Usage : make export v=vX.XX [yaml=1] [all=1] [excl=\"file1,dir/*\"]"; exit 1; fi
	@CMD="chmod +x tools/export_codebase.py && python tools/export_codebase.py $(v)"; \
	if [ -n "$(yaml)" ]; then CMD="$$CMD --include-yaml"; fi; \
	if [ -n "$(all)" ]; then CMD="$$CMD --all"; fi; \
	if [ -n "$(excl)" ]; then CMD="$$CMD --excl \"$(excl)\""; fi; \
	$(EXEC_SH) "$$CMD"

release:
	@if [ -z "$(m)" ] || [ -z "$(v)" ]; then echo "❌ Usage : make release m=\"feat: message\" v=vX.XX"; exit 1; fi
	@$(EXEC_SH) "chmod +x tools/release.sh && ./tools/release.sh \"$(m)\" \"$(v)\""

clean:
	@echo "=================================================="
	@echo "🧹 CLEANING CACHES AND ARTIFACTS..."
	@echo "=================================================="
	rm -rf .mypy_cache .pytest_cache
	find . -type d -name "__pycache__" -exec rm -rf {} +
	@echo "✅ Environment cleaned."

# ==========================================
# MAINTENANCE TARGETS (Path Updates)
# ==========================================
update_paths:
	@if [ -z "$(v)" ]; then \
		echo "❌ Error: Variable 'v' (version) is required."; \
		echo "💡 Usage : make update_paths v=v1.10"; \
		exit 1; \
	fi
	@if [ ! -d "docs/$(v)" ]; then \
		echo "❌ Error: Directory docs/$(v) does not exist."; \
		exit 1; \
	fi
	@echo "=================================================="
	@echo "🔄 UPDATING PATHS TO docs/$(v)/"
	@echo "=================================================="
	@$(EXEC_SH) "find docs/$(v) -type f -name '*.yaml' -exec sed -i -E 's|docs/v[0-9]+\.[0-9]+[a-z]?|docs/$(v)|g' {} + && find docs/$(v) -type f -name '*.txt' -exec sed -i -E 's|docs/v[0-9]+\.[0-9]+[a-z]?|docs/$(v)|g' {} +"
	@echo "✅ Files successfully updated in docs/$(v)/"