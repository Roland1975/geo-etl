# makefiles/02_datalake_valhalla.mk
# VERSION ID: 05

.PHONY: fetch-overture audit-overture prep-transit check-valhalla clean-valhalla build-config build-support build-tiles build-extract build-transit build-extract-transit build-valhalla start-valhalla

fetch-overture:
	@echo "=================================================="
	@echo "🌍 FETCHING OVERTURE MAPS DATA..."
	@echo "=================================================="
	@CMD="python tools/fetch_overture.py"; \
	if [ -n "$(dataset)" ]; then CMD="$$CMD --dataset \"$(dataset)\""; fi; \
	if [ -n "$(lean)" ]; then CMD="$$CMD --lean"; fi; \
	if [ -n "$(all)" ]; then CMD="$$CMD --all"; fi; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Overture data fetched successfully."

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

check-valhalla:
	@echo "=================================================="
	@echo "🔍 CHECKING VALHALLA PREREQUISITES..."
	@echo "=================================================="
	@$(EXEC_PY) -c "import sys; from config.settings import CONFIG; from pathlib import Path; pbf=Path('data/in/osm/2026-09-09/belgium.osm.pbf'); gtfs=Path(str(CONFIG['global.gtfs_base_dir'])); err_pbf = not pbf.exists(); err_gtfs = not gtfs.exists(); print('Checking OSM PBF...'); print(f'❌ Error: OSM PBF missing at {pbf}') if err_pbf else None; print('Checking GTFS base...'); print(f'❌ Error: GTFS folder missing at {gtfs}') if err_gtfs else None; sys.exit(1 if (err_pbf or err_gtfs) else 0)"
	@echo "✅ Compilation prerequisites OK."

clean-valhalla:
	@echo "=================================================="
	@echo "🧹 CLEANING VALHALLA CACHE (Full Wipe)..."
	@echo "=================================================="
	@docker ps -a -q --filter "name=valhalla" | xargs -r docker rm -f || true
	@docker run --rm -u root -v $(ROOT_DIR)/data:/data condaforge/miniforge3:latest bash -c "rm -rf /data/valhalla_tiles/* && mkdir -p /data/valhalla_tiles/admin_data /data/valhalla_tiles/transit_tiles /data/valhalla_tiles/timezone_data && chown -R 59999:59999 /data/valhalla_tiles && chmod -R 775 /data/valhalla_tiles"
	@echo "✅ Cache wiped and directories recreated."

build-config: check-valhalla prep-transit clean-valhalla
	@echo "⚙️ [0/5] GENERATING VALHALLA CONFIGURATION..."
	@bash -c "set -o pipefail; $(COMPOSE) run --rm --entrypoint bash valhalla -c 'valhalla_build_config --mjolnir-max-cache-size 536870912 --mjolnir-tile-dir /custom_files/valhalla_tiles --mjolnir-tile-extract /custom_files/valhalla_tiles.tar --mjolnir-timezone /custom_files/timezone_data/timezones.sqlite --mjolnir-admin /custom_files/admin_data/admins.sqlite --mjolnir-transit-dir /custom_files/transit_tiles --mjolnir-transit-feeds-dir /gtfs_feeds > /custom_files/valhalla.json' 2>&1 | tee data/valhalla_step0_config.log"

build-support: build-config
	@echo "🏗 [1/5] BUILDING ADMINS AND TIMEZONES..."
	@bash -c "set -o pipefail; $(COMPOSE) run --rm --entrypoint bash valhalla -c 'valhalla_build_admins -c /custom_files/valhalla.json /osm/belgium.osm.pbf && valhalla_build_timezones /custom_files/valhalla.json > /custom_files/timezone_data/timezones.sqlite' 2>&1 | tee data/valhalla_step1_support.log"

build-tiles:
	@echo "🏗 [2/5] BUILDING ROAD ROUTING TILES..."
	@bash -c "set -o pipefail; $(COMPOSE) run --rm --entrypoint bash valhalla -c 'valhalla_build_tiles -c /custom_files/valhalla.json /osm/belgium.osm.pbf' 2>&1 | tee data/valhalla_step2_tiles.log"

build-extract:
	@echo "📦 [3/5] BUILDING INITIAL VALHALLA EXTRACT (TAR)..."
	@bash -c "set -o pipefail; $(COMPOSE) run --rm -e build_tar=Force -e serve_tiles=False valhalla 2>&1 | tee data/valhalla_step3_extract.log"

build-transit:
	@echo "🚌 [4/5] INGESTING & CONVERTING GTFS TRANSIT DATA..."
	@bash -c "set -o pipefail; $(COMPOSE) run --rm --entrypoint bash valhalla -c 'valhalla_ingest_transit -c /custom_files/valhalla.json && valhalla_convert_transit -c /custom_files/valhalla.json' 2>&1 | tee data/valhalla_step4_transit.log"

build-extract-transit:
	@echo "📦 [5/5] REBUILDING VALHALLA EXTRACT (TRANSIT DATA)..."
	@bash -c "set -o pipefail; $(COMPOSE) run --rm -e build_tar=Force -e serve_tiles=False valhalla 2>&1 | tee data/valhalla_step5_extract_transit.log"

build-valhalla: build-support build-tiles build-extract build-transit build-extract-transit
	@echo "✅ VALHALLA FULL BUILD COMPLETE."

start-valhalla:
	@echo "🚀 STARTING DUAL VALHALLA SERVERS (valhalla & valhalla-2)..."
	@$(COMPOSE) up -d valhalla valhalla-2
	@echo "✅ Dual Valhalla servers started (Ports 8002 & 8003)."
