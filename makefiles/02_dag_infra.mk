# makefiles/02_dag_infra.mk

.PHONY: sources-discover sources-fetch infra-prepare infra-sources-status infra-audit infra-activate infra infra-status infra-check infra-promote infra-rollback infra-migrate infra-cache-status infra-cache-purge infra-map valhalla-restart valhalla-stop valhalla-start

# Purpose: Discover upstream GTFS and OSM Geofabrik sources and write drop diff manifest and checklist
# Examples:
#   make sources-discover
#   make sources-discover toi=benelux_fr_de drop=2026-11-26 offline=1
sources-discover:
	@CMD="python tools/discover_sources.py --discover$(if $(toi), --toi \"$(toi)\",)$(if $(drop), --drop \"$(drop)\",)$(if $(target_drop), --target-drop \"$(target_drop)\",)$(if $(overture_release), --overture-release \"$(overture_release)\",)$(if $(filter 1 true TRUE yes,$(offline)), --offline,)"; \
	$(EXEC_SH) "$$CMD"

# Purpose: Atomically fetch OSM and GTFS sources from discovery_manifest.json with checksum verification
# Examples:
#   make sources-fetch
#   make sources-fetch target_drop=2026-12-02 only=osm dry_run=1
#   make sources-fetch drop=2026-12-02 keys=be_national,be_gtfs force=1
sources-fetch:
	@CMD="python tools/discover_sources.py --fetch$(if $(target_drop), --target-drop \"$(target_drop)\",$(if $(drop), --target-drop \"$(drop)\",))$(if $(only), --only \"$(only)\",)$(if $(keys), --keys \"$(keys)\",)$(if $(filter 1 true TRUE yes,$(force)), --force,)$(if $(filter 1 true TRUE yes,$(dry_run)), --dry-run,)"; \
	$(EXEC_SH) "$$CMD"

# Purpose: Compile monthly raw drop into prepared OSM and GTFS sources with P90 date election and 4-config sync
# Examples:
#   make infra-prepare
#   make infra-prepare drop=2026-11-26 force=1
#   make infra-prepare drop=2026-11-26 no_sync=1
infra-prepare:
	@echo "=================================================="
	@echo "🏗️ PREPARING MONTHLY INFRA SOURCES (OSM + GTFS + P90 DATE ELECTION) [GLOBAL-ARC-32]..."
	@echo "=================================================="
	@CMD="python tools/prepare_infra_sources.py --build$(if $(drop), --drop \"$(drop)\",)$(if $(filter 1 true TRUE yes,$(force)), --force,)$(if $(filter 1 true TRUE yes,$(no_sync)), --no-sync-configs,)"; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Infra prepared sources build completed."

# Purpose: Display compiled infra prepared manifest, elected reference date, symlink, and sources
# Examples:
#   make infra-sources-status
#   make infra-sources-status drop=2026-11-26
infra-sources-status:
	@CMD="python tools/prepare_infra_sources.py --status$(if $(drop), --drop \"$(drop)\",)"; \
	$(EXEC_SH) "$$CMD"

# Purpose: Run read-only pre-flight audit of a raw monthly drop (OSM, GTFS, profiles, H3 Res 6 plan)
# Examples:
#   make infra-audit
#   make infra-audit drop=2026-12-04 profile=benelux_fr_de__gtfs_peak
infra-audit:
	@CMD="python tools/prepare_infra_sources.py --audit$(if $(drop), --drop \"$(drop)\",)$(if $(profile), --profile \"$(profile)\",)"; \
	$(EXEC_SH) "$$CMD"

# Purpose: Run the INFRA compilation DAG (Audit, GTFS, Baseline, Valhalla, Swap, Isochrones 40/45, Pillars 50, Probes 55)
# Examples:
#   make infra
#   make infra && make infra-status
infra:
	@echo "=================================================="
	@echo "🏗️  RUNNING GEO ETL INFRA DAG..."
	@echo "=================================================="
	@$(EXEC_PY) main.py --dag infra

# Purpose: Generate dynamic INFRA DAG override.ini for stages, drop, TOI, GTFS profile, and lineage pinning
# Examples:
#   make infra-activate stages="0-55" drop=2026-12-04 toi=brussels
#   make infra-activate stages="5-55" profile=benelux_fr_de__gtfs_peak
#   make infra-activate stages="40-55" baseline_run=ISO_20261208T081258_2026-11-18.0_benelux_border_corridor_brussels
infra-activate:
	@STAGES="$(if $(stages),$(stages),$(aliases))"; \
	if [ -z "$$STAGES" ]; then echo "❌ Usage: make infra-activate stages=\"0-55\" [drop=YYYY-MM-DD] [toi=...] [dataset=...] [release=...] [profile=...] [osm_release=...] [gtfs_release=...] [baseline_run=...] [graph_hash=...] [res6_scope=...]"; exit 1; fi; \
	CMD="python tools/toggle_aliases.py --dag infra --stages \"$$STAGES\""; \
	if [ -n "$(drop)" ]; then CMD="$$CMD --drop \"$(drop)\""; fi; \
	if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
	if [ -n "$(dataset)" ]; then CMD="$$CMD --dataset \"$(dataset)\""; fi; \
	if [ -n "$(release)" ]; then CMD="$$CMD --release \"$(release)\""; fi; \
	if [ -n "$(profile)" ]; then CMD="$$CMD --gtfs-profile \"$(profile)\""; fi; \
	if [ -n "$(osm_release)" ]; then CMD="$$CMD --osm-release \"$(osm_release)\""; fi; \
	if [ -n "$(gtfs_release)" ]; then CMD="$$CMD --gtfs-release \"$(gtfs_release)\""; fi; \
	if [ -n "$(baseline_run)" ]; then CMD="$$CMD --baseline-run \"$(baseline_run)\""; fi; \
	if [ -n "$(graph_hash)" ]; then CMD="$$CMD --graph-hash \"$(graph_hash)\""; fi; \
	if [ -n "$(res6_scope)" ]; then CMD="$$CMD --res6-scope \"$(res6_scope)\""; fi; \
	$(EXEC_SH) "$$CMD"

# Purpose: Display infra_v3 manifests, osm_graph_hash, v3_tables_complete, revisions, symlink, and Valhalla health
# Examples:
#   make infra-status
#   make infra-status && make infra-check offline=1
infra-status:
	@$(EXEC_PY) tools/build_transit_baseline.py --infra-status

# Purpose: Run Fail-Fast check of infra_v3 manifests, h3_res6_v3 cache, symlink, and Valhalla probes (offline=1 skips HTTP)
# Examples:
#   make infra-check
#   make infra-check offline=1
infra-check:
	@echo "=================================================="
	@echo "🔍 CHECKING INFRA MANIFESTS, ACTIVE SYMLINK & VALHALLA MULTIMODAL HEALTH [REG-VAL-06] [GLOBAL-ARC-52]..."
	@echo "=================================================="
	@$(EXEC_PY) tools/build_transit_baseline.py --infra-check$(if $(filter 1 true TRUE yes,$(offline)), --offline,)
	@echo "✅ Infra manifests, active symlink & Valhalla checks OK."

# Purpose: Atomically promote a compiled infra_v3 profile or revision to the active symlink
# Examples:
#   make infra-promote profile=benelux_fr_de__gtfs_peak
#   make infra-promote rev=REV_20261204
infra-promote:
	@TARGET="$(if $(profile),$(profile),$(rev))"; \
	if [ -z "$$TARGET" ]; then echo "❌ Usage: make infra-promote profile=<profile_id> | rev=<REV_*>"; exit 1; fi; \
	echo "=================================================="; \
	echo "🚀 PROMOTING INFRA PROFILE/REVISION: $$TARGET [REG-VAL-11] [GLOBAL-ARC-52]..."; \
	echo "=================================================="; \
	$(EXEC_PY) tools/build_transit_baseline.py --infra-promote "$$TARGET"
	@echo "✅ Infra promotion completed."

# Purpose: Perform O(1) rollback of the active INFRA pointer to a previous revision
# Examples:
#   make infra-rollback
#   make infra-rollback rev=REV_20261204
infra-rollback:
	@echo "=================================================="
	@echo "⏪ ROLLING BACK INFRA REVISION$(if $(rev), TO $(rev), (previous_revision_id)) [REG-VAL-11] [GLOBAL-ARC-52]..."
	@echo "=================================================="
	@$(EXEC_PY) tools/build_transit_baseline.py --infra-rollback$(if $(rev), "$(rev)",)
	@echo "✅ Infra rollback completed."

# Purpose: Perform lossless migration of data/infra/ disk layout (infra_v3, h3_res6_v1, and O(1) h3_res6_v2)
# Examples:
#   make infra-migrate to_v3=1 dry_run=1
#   make infra-migrate to_h3_res6=1 dry_run=1
#   make infra-migrate to_h3_res6_v2=1 dry_run=1
infra-migrate:
	@echo "=================================================="
	@echo "🔄 MIGRATING INFRA DISK LAYOUT TO data/infra/ (infra_v3 / h3_res6_v1 / h3_res6_v2 / h3_res6_v3) [REG-VAL-11]..."
	@echo "=================================================="
	@CMD="python tools/migrate_infra_layout.py$(if $(filter 1 true TRUE yes,$(to_v3)), --to-v3,)$(if $(filter 1 true TRUE yes,$(to_h3_res6)), --to-h3-res6,)$(if $(filter 1 true TRUE yes,$(to_h3_res6_v2)), --to-h3-res6-v2,)$(if $(legacy_hash), --legacy-hash \"$(legacy_hash)\",)$(if $(filter 1 true TRUE yes,$(dry_run)), --dry-run,)$(if $(filter 1 true TRUE yes,$(rollback)), --rollback,)"; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Infra disk layout operation completed."

# Purpose: Display H3 Res 6 Valhalla cache status and TOI tile coverage (pass hashes=1 for detailed hashes and missing tile IDs)
# Examples:
#   make infra-cache-status
#   make infra-cache-status profile=benelux_fr_de__gtfs_peak toi=brussels
#   make infra-cache-status hashes=1
infra-cache-status:
	@CMD="python tools/build_transit_baseline.py --infra-cache-status$(if $(profile), --profile \"$(profile)\",)$(if $(toi), --toi \"$(toi)\",)$(if $(filter 1 true TRUE yes,$(hashes)), --hashes,)"; \
	$(EXEC_SH) "$$CMD"

# Purpose: Selectively purge H3 Res 6 Valhalla cache partitions by cell, profile, or table
# Examples:
#   make infra-cache-purge all=1 dry_run=1
#   make infra-cache-purge h3_res6=861fa4b07ffffff profile=benelux_fr_de__gtfs_peak
infra-cache-purge:
	@echo "=================================================="
	@echo "🧹 SELECTIVE H3 RES 6 VALHALLA CACHE PURGE [REG-VAL-11] [GLOBAL-ARC-52]..."
	@echo "=================================================="
	@CMD="python tools/build_transit_baseline.py --infra-cache-purge$(if $(h3_res6), --h3-res6 \"$(h3_res6)\",)$(if $(profile), --profile \"$(profile)\",)$(if $(table), --table \"$(table)\",)$(if $(filter 1 true TRUE yes,$(all)), --all,)$(if $(filter 1 true TRUE yes,$(dry_run)), --dry-run,)"; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Selective Valhalla cache purge completed."

# Purpose: Export the 4 geojson.io diagnostic maps (profiles, TOIs, H3 Res 6 coverage, footprints)
# Examples:
#   make infra-map
#   make infra-map profile=benelux_fr_de__gtfs_peak
infra-map:
	@echo "=================================================="
	@echo "🗺️  EXPORTING INFRA DIAGNOSTIC GEOJSON MAPS [TOOL-DEVEX-02]..."
	@echo "=================================================="
	@CMD="python tools/export_infra_maps.py$(if $(profile), --profile \"$(profile)\",)"; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Infra GeoJSON maps exported."

# Purpose: Recreate Dual-Valhalla containers under infra_swap_lock and verify multimodal health
# Examples:
#   make valhalla-restart
#   make valhalla-restart && make infra-status
valhalla-restart:
	@echo "=================================================="
	@echo "🔄 RESTARTING DUAL-VALHALLA SERVICES & CHECKING MULTIMODAL HEALTH [REG-VAL-10] [REG-VAL-06]..."
	@echo "=================================================="
	@$(EXEC_PY) tools/build_transit_baseline.py --valhalla-restart
	@echo "✅ Dual-Valhalla services restarted and multimodal probes OK."

# Purpose: Stop Dual-Valhalla containers under infra_swap_lock and log cgroup v2 RSS delta
# Examples:
#   make valhalla-stop
#   make valhalla-stop && make infra-status
valhalla-stop:
	@echo "=================================================="
	@echo "🛑 STOPPING DUAL-VALHALLA SERVICES [REG-VAL-10] [TOOL-DEVEX-06]..."
	@echo "=================================================="
	@$(EXEC_PY) tools/build_transit_baseline.py --valhalla-stop
	@echo "✅ Dual-Valhalla services stopped."

# Purpose: Start Dual-Valhalla containers under infra_swap_lock and verify multimodal health
# Examples:
#   make valhalla-start
#   make valhalla-start && make infra-status
valhalla-start:
	@echo "=================================================="
	@echo "▶️  STARTING DUAL-VALHALLA SERVICES & CHECKING MULTIMODAL HEALTH [REG-VAL-10] [REG-VAL-06]..."
	@echo "=================================================="
	@$(EXEC_PY) tools/build_transit_baseline.py --valhalla-start
	@echo "✅ Dual-Valhalla services started and multimodal probes OK."

prune-valhalla-cache:
	@echo "=================================================="
	@echo "🧹 PRUNING OBSOLETE VALHALLA PARQUET CACHE [REG-VAL-11]..."
	@echo "=================================================="
	@CMD="python tools/build_transit_baseline.py --prune-valhalla-cache$(if $(filter 1 true TRUE yes,$(all)), --prune-all,)"; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Valhalla Parquet cache pruned."

# ==============================================================================
# DEPRECATED LEGACY WRAPPERS (delegating to the INFRA DAG [GLOBAL-ARC-52])
# ==============================================================================
prep-transit:
	@echo "⚠️ DEPRECATED: Use 'make infra-activate stages=\"5,10\" && make infra' instead."
	@$(MAKE) --no-print-directory infra-activate stages="5,10" && $(MAKE) --no-print-directory infra

check-valhalla:
	@echo "⚠️ DEPRECATED: Use 'make infra-check' instead."
	@$(MAKE) --no-print-directory infra-check

build-valhalla:
	@echo "⚠️ DEPRECATED: Use 'make infra-activate stages=\"5,10,20,30\" && make infra' instead."
	@$(MAKE) --no-print-directory infra-activate stages="5,10,20,30" && $(MAKE) --no-print-directory infra

start-valhalla:
	@echo "⚠️ DEPRECATED: Use 'make infra-activate stages=\"30\" && make infra' instead."
	@$(MAKE) --no-print-directory infra-activate stages="30" && $(MAKE) --no-print-directory infra

build-valhalla-isochrones:
	@echo "⚠️ DEPRECATED: Use 'make infra-activate stages=\"40\" [toi=...] && make infra' instead."
	@if [ -n "$(modes)" ] || [ -n "$(origins)" ]; then \
		CMD="python tools/build_valhalla_isochrones.py"; \
		if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
		if [ -n "$(modes)" ]; then CMD="$$CMD --modes \"$(modes)\""; fi; \
		if [ -n "$(origins)" ]; then CMD="$$CMD --origins-parquet \"$(origins)\""; fi; \
		$(EXEC_SH) "$$CMD"; \
	else \
		$(MAKE) --no-print-directory infra-activate stages="40" $(if $(toi),toi="$(toi)",) && $(MAKE) --no-print-directory infra; \
	fi
