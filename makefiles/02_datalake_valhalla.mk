# makefiles/02_datalake_valhalla.mk

.PHONY: fetch-overture audit-overture prep-transit check-valhalla build-valhalla-isochrones prune-valhalla-cache infra-migrate clean-valhalla build-config build-support build-tiles build-extract build-transit build-extract-transit build-valhalla start-valhalla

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
	@$(EXEC_SH) "mkdir -p tmp && python tools/build_transit_baseline.py 2>&1 | tee tmp/prep_transit.log"
	@echo "✅ Transit Baseline ready. Logs saved to tmp/prep_transit.log."

infra-migrate:
	@echo "=================================================="
	@echo "🔄 MIGRATING INFRA DISK LAYOUT TO data/infra/ (infra_v2) [REG-VAL-11]..."
	@echo "=================================================="
	@CMD="python tools/migrate_infra_layout.py"; \
	if [ -n "$(dry_run)" ]; then CMD="$$CMD --dry-run"; fi; \
	if [ -n "$(rollback)" ]; then CMD="$$CMD --rollback"; fi; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Infra disk layout operation completed."

check-valhalla:
	@echo "=================================================="
	@echo "🔍 CHECKING VALHALLA PREREQUISITES & MULTIMODAL GTFS HEALTH [REG-VAL-06]..."
	@echo "=================================================="
	@$(EXEC_PY) tools/build_transit_baseline.py --check-valhalla
	@echo "✅ Valhalla prerequisites & multimodal GTFS probes OK on valhalla and valhalla-2."

build-valhalla-isochrones:
	@echo "=================================================="
	@echo "🗺️ BUILDING OFFLINE VALHALLA ISOCHRONES H3 RES 9 [REG-VAL-12]..."
	@echo "=================================================="
	@CMD="python tools/build_valhalla_isochrones.py"; \
	if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
	if [ -n "$(modes)" ]; then CMD="$$CMD --modes \"$(modes)\""; fi; \
	if [ -n "$(origins)" ]; then CMD="$$CMD --origins-parquet \"$(origins)\""; fi; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Offline Valhalla H3 Res 9 isochrones built and validated."

prune-valhalla-cache:
	@echo "=================================================="
	@echo "🧹 PRUNING OBSOLETE VALHALLA PARQUET CACHE [REG-VAL-11]..."
	@echo "=================================================="
	@CMD="python tools/build_transit_baseline.py --prune-valhalla-cache"; \
	if [ -n "$(all)" ]; then CMD="$$CMD --prune-all"; fi; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Valhalla Parquet cache pruned."

clean-valhalla:
	@echo "=================================================="
	@echo "🧹 CLEANING VALHALLA CACHE (Full Wipe)..."
	@echo "=================================================="
	@docker ps -a -q --filter "name=valhalla" | xargs -r docker rm -f || true
	@docker run --rm -u root -v $(ROOT_DIR)/data:/data condaforge/miniforge3:latest bash -c "rm -rf /data/valhalla_tiles/* && mkdir -p /data/valhalla_tiles/admin_data /data/valhalla_tiles/transit_tiles /data/valhalla_tiles/timezone_data && chown -R 59999:59999 /data/valhalla_tiles && chmod -R 775 /data/valhalla_tiles"
	@echo "✅ Cache wiped and directories recreated."

build-config: prep-transit clean-valhalla
	@echo "⚙️ [0/4] VERIFYING PREREQUISITES & GENERATING VALHALLA CONFIGURATION..."
	@$(EXEC_PY) tools/build_transit_baseline.py --check-prereqs
	@bash -c "set -o pipefail; $(COMPOSE) run --rm --entrypoint bash valhalla -c 'valhalla_build_config --mjolnir-max-cache-size 536870912 --mjolnir-tile-dir /custom_files/valhalla_tiles --mjolnir-tile-extract /custom_files/valhalla_tiles.tar --mjolnir-timezone /custom_files/timezone_data/timezones.sqlite --mjolnir-admin /custom_files/admin_data/admins.sqlite --mjolnir-transit-dir /custom_files/transit_tiles --mjolnir-transit-feeds-dir /gtfs_feeds > /custom_files/valhalla.json' 2>&1 | tee data/valhalla_step0_config.log"

build-support: build-config
	@echo "🏗 [1/4] BUILDING ADMINS AND TIMEZONES..."
	@bash -c "set -o pipefail; $(COMPOSE) run --rm --entrypoint bash valhalla -c 'valhalla_build_admins -c /custom_files/valhalla.json /osm/belgium.osm.pbf && valhalla_build_timezones /custom_files/valhalla.json > /custom_files/timezone_data/timezones.sqlite' 2>&1 | tee data/valhalla_step1_support.log"

build-transit:
	@echo "🚌 [2/4] INGESTING & CONVERTING GTFS TRANSIT DATA..."
	@bash -c "set -o pipefail; $(COMPOSE) run --rm --entrypoint bash valhalla -c 'valhalla_ingest_transit -c /custom_files/valhalla.json && valhalla_convert_transit -c /custom_files/valhalla.json' 2>&1 | tee data/valhalla_step4_transit.log"

build-tiles:
	@echo "🏗 [3/4] BUILDING ROAD ROUTING TILES & CONNECTING TRANSIT..."
	@bash -c "set -o pipefail; $(COMPOSE) run --rm --entrypoint bash valhalla -c 'rm -rf /custom_files/valhalla_tiles/* /custom_files/valhalla_tiles.tar && python3 -c \"import struct,os,sys;b=bytearray(open(sys.argv[1],sys.argv[2]).read());b[2705487:2705491]=struct.pack(sys.argv[3],-4789);open(sys.argv[4],sys.argv[5]).write(b);os.chmod(sys.argv[4],0o755)\" /usr/local/bin/valhalla_build_tiles rb \"<i\" /tmp/vbt wb && /tmp/vbt -c /custom_files/valhalla.json /osm/belgium.osm.pbf && python3 -c \"import glob,struct,sys;g,rb,wb,fq,fi,m=sys.argv[1:7];[open(p,wb).write(b) for p in glob.glob(g) for b in [bytearray(open(p,rb).read())] for q5 in [struct.unpack(fq,b[40:48])[0]] for nc,ec,tc in [(q5&0x1fffff,(q5>>21)&0x1fffff,struct.unpack(fi,b[48:52])[0]&0x3fffff)] for eo in [272+nc*32+tc*8] if any(b.__setitem__(slice(eo+i*48+24,eo+i*48+32),struct.pack(fq,struct.unpack(fq,b[eo+i*48+24:eo+i*48+32])[0]&~0x4004)) or True for i in range(ec) if (m in p or (struct.unpack(fq,b[eo+i*48:eo+i*48+8])[0]&7)==3) and (struct.unpack(fq,b[eo+i*48+24:eo+i*48+32])[0]&0x4004))]\" \"/custom_files/valhalla_tiles/[0123]/000/*/*.gph\" rb wb \"<Q\" \"<I\" \"/3/\"' 2>&1 | tee data/valhalla_step2_tiles.log"

build-extract:
	@echo "📦 [4/4] BUILDING VALHALLA EXTRACT TAR WITH ROAD & TRANSIT TILES..."
	@bash -c "set -o pipefail; $(COMPOSE) run --rm -e build_tar=Force -e serve_tiles=False valhalla 2>&1 | tee data/valhalla_step3_extract.log"

build-extract-transit:
	@echo "📦 [4/4] BUILDING VALHALLA EXTRACT TAR WITH ROAD & TRANSIT TILES..."
	@bash -c "set -o pipefail; $(COMPOSE) run --rm -e build_tar=Force -e serve_tiles=False valhalla 2>&1 | tee data/valhalla_step5_extract_transit.log"

build-valhalla: build-support build-transit build-tiles build-extract-transit
	@echo "✅ VALHALLA FULL BUILD COMPLETE."

start-valhalla:
	@echo "🚀 STARTING DUAL VALHALLA SERVERS (valhalla & valhalla-2)..."
	@$(COMPOSE) up -d --force-recreate valhalla valhalla-2
	@echo "✅ Dual Valhalla servers started (Ports 8002 & 8003)."
