# Makefile
# VERSION ID: 08

# Environment detection (Host vs Container)
DOCKER_ENV := $(wildcard /.dockerenv)

# ==========================================
# EXECUTION TARGETS (Pipeline)
# ==========================================
# Executes the main ETL pipeline.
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
# VALHALLA TARGETS (Phase 2 - Decoupling)
# [REG-VAL-01] Strict Dockerized Valhalla Graph Build
# ==========================================
check-valhalla:
	@echo "=================================================="
	@echo "🔍 CHECKING VALHALLA PREREQUISITES..."
	@echo "=================================================="
	@if [ ! -f "data/in/osm/2026-09-09/belgium.osm.pbf" ]; then echo "❌ Error: OSM PBF missing."; exit 1; fi
	@if [ ! -d "data/in/gtfs/20261002" ]; then echo "❌ Error: GTFS folder missing."; exit 1; fi
	@echo "✅ Compilation prerequisites OK."

clean-valhalla:
	@echo "=================================================="
	@echo "🧹 CLEANING VALHALLA CACHE (Full Wipe)..."
	@echo "=================================================="
	# Arrêt et suppression forcée de TOUS les conteneurs liés à Valhalla (serveur et tâches éphémères)
	@docker ps -a -q --filter "name=valhalla" | xargs -r docker rm -f
	# Total wipe to guarantee a clean slate environment
	sudo rm -rf data/valhalla_tiles/*
	sudo mkdir -p data/valhalla_tiles/admin_data
	sudo mkdir -p data/valhalla_tiles/transit_tiles
	sudo mkdir -p data/valhalla_tiles/timezone_data
	# Attribution stricte des permissions à l'utilisateur interne Valhalla (UID 59999)
	sudo chown -R 59999:59999 data/valhalla_tiles
	sudo chmod -R 775 data/valhalla_tiles
	@echo "✅ Cache wiped and directories recreated."

# STEP 0: Generate Configuration from scratch
build-config: check-valhalla clean-valhalla
	@echo "=================================================="
	@echo "⚙️ [0/5] GENERATING VALHALLA CONFIGURATION..."
	@echo "=================================================="
	@bash -c "set -o pipefail; docker compose run --rm --entrypoint bash valhalla -c 'valhalla_build_config --mjolnir-tile-dir /custom_files/valhalla_tiles --mjolnir-tile-extract /custom_files/valhalla_tiles.tar --mjolnir-timezone /custom_files/timezone_data/timezones.sqlite --mjolnir-admin /custom_files/admin_data/admins.sqlite --mjolnir-transit-dir /custom_files/transit_tiles --mjolnir-transit-feeds-dir /gtfs_feeds > /custom_files/valhalla.json' 2>&1 | tee data/valhalla_step0_config.log"

# STEP 1: Admin boundaries and Timezones
build-support: build-config
	@echo "=================================================="
	@echo "🏗 [1/5] BUILDING ADMINS AND TIMEZONES..."
	@echo "=================================================="
	@bash -c "set -o pipefail; docker compose run --rm --entrypoint bash valhalla -c 'valhalla_build_admins -c /custom_files/valhalla.json /osm/belgium.osm.pbf && valhalla_build_timezones /custom_files/valhalla.json > /custom_files/timezone_data/timezones.sqlite' 2>&1 | tee data/valhalla_step1_support.log"
	
# STEP 2: Core routing graph (MUST PRECEDE TRANSIT)
build-tiles:
	@echo "=================================================="
	@echo "🏗 [2/5] BUILDING ROAD ROUTING TILES..."
	@echo "=================================================="
	@bash -c "set -o pipefail; docker compose run --rm --entrypoint bash valhalla -c 'valhalla_build_tiles -c /custom_files/valhalla.json /osm/belgium.osm.pbf' 2>&1 | tee data/valhalla_step2_tiles.log"

# ==========================================
# STEP 3: BUILD EXTRACT (Initial)
# ==========================================
build-extract:
	@echo "=================================================="
	@echo "📦 [3/5] BUILDING INITIAL VALHALLA EXTRACT (TAR)..."
	@echo "=================================================="
	@bash -c "set -o pipefail; docker compose run --rm -e build_tar=Force -e serve_tiles=False valhalla 2>&1 | tee data/valhalla_step3_extract.log"
	@echo "✅ Initial extract built."

# STEP 4: GTFS integration (Ingest & Convert)
# [REG-GEN-DAT-01] Ensure step_init has patched calendars prior to this step
build-transit:
	@echo "=================================================="
	@echo "🚌 [4/5] INGESTING & CONVERTING GTFS TRANSIT DATA..."
	@echo "=================================================="
	@bash -c "set -o pipefail; docker compose run --rm --entrypoint bash valhalla -c 'valhalla_ingest_transit -c /custom_files/valhalla.json && valhalla_convert_transit -c /custom_files/valhalla.json' 2>&1 | tee data/valhalla_step4_transit.log"

# ==========================================
# STEP 5: REBUILD EXTRACT (Post-Transit)
# ==========================================
build-extract-transit:
	@echo "=================================================="
	@echo "📦 [5/5] REBUILDING VALHALLA EXTRACT (TRANSIT DATA)..."
	@echo "=================================================="
	@bash -c "set -o pipefail; docker compose run --rm -e build_tar=Force -e serve_tiles=False valhalla 2>&1 | tee data/valhalla_step5_extract_transit.log"
	@echo "✅ Final extract built."

# MAIN BUILD COMMAND: Orchestrates all steps in the strict sequential order
build-valhalla: build-support build-tiles build-extract build-transit build-extract-transit
	@echo "=================================================="
	@echo "✅ VALHALLA FULL BUILD COMPLETE."
	@echo "=================================================="

start-valhalla:
	@echo "=================================================="
	@echo "🚀 STARTING VALHALLA SERVER..."
	@echo "=================================================="
	docker compose up -d valhalla
	@echo "✅ Server started (Port 8002)."

# ==========================================
# TESTING TARGETS (Tollgate CI/CD)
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
# DOCUMENTATION TARGETS (HTML)
# ==========================================
doc:
	@if [ -z "$(v)" ] || [ -z "$(r)" ]; then \
		echo "❌ Error: Variables 'v' (version) and 'r' (run_dir) are required."; \
		echo "💡 Usage : make doc v=vX.XX r=data/runs/ISO_XXXXXX"; \
		exit 1; \
	fi
	@python tools/generate_docs.py $(v) --run-dir $(r)

# ==========================================
# EXPORT TARGETS (Codebase Audit)
# ==========================================
export:
	@if [ -z "$(v)" ]; then \
		echo "❌ Error: Version variable 'v' is not defined."; \
		echo "💡 Usage : make export v=vX.XX"; \
		exit 1; \
	fi
	@chmod +x tools/export_codebase.py
	@python tools/export_codebase.py $(v)

# ==========================================
# MAINTENANCE TARGETS (Path Updates)
# ==========================================
update_paths:
	@if [ -z "$(v)" ]; then \
		echo "❌ Error: Variable 'v' (version) is required."; \
		echo "💡 Usage : make update_paths v=v0.56"; \
		exit 1; \
	fi
	@if [ ! -d "docs/$(v)" ]; then \
		echo "❌ Error: Directory docs/$(v) does not exist."; \
		exit 1; \
	fi
	@echo "=================================================="
	@echo "🔄 UPDATING PATHS TO docs/$(v)/"
	@echo "=================================================="
ifeq ($(DOCKER_ENV),)
	@docker exec -it geo-etl bash -c "find docs/$(v) -type f \( -name '*.yaml' -o -name '*.txt' \) -exec sed -i -E 's|docs/v[0-9]+\.[0-9]+[a-z]?|docs/$(v)|g' {} +"
else
	@find docs/$(v) -type f \( -name '*.yaml' -o -name '*.txt' \) -exec sed -i -E 's|docs/v[0-9]+\.[0-9]+[a-z]?|docs/$(v)|g' {} +
endif
	@echo "✅ Files successfully updated in docs/$(v)/"

# ==========================================
# PUBLISHING TARGETS (Release)
# ==========================================
release:
	@if [ -z "$(m)" ] || [ -z "$(v)" ]; then \
		echo "❌ Error: Variables 'm' (message) and 'v' (version) are required."; \
		echo "💡 Usage : make release m=\"feat: message\" v=vX.XX"; \
		exit 1; \
	fi
	@chmod +x tools/release.sh
	@./tools/release.sh "$(m)" "$(v)"

# ==========================================
# CLEANUP TARGETS
# ==========================================
clean:
	@echo "=================================================="
	@echo "🧹 CLEANING CACHES AND ARTIFACTS..."
	@echo "=================================================="
	rm -rf .mypy_cache .pytest_cache
	find . -type d -name "__pycache__" -exec rm -rf {} +
	@echo "✅ Environment cleaned."