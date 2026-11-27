# makefiles/02_dag_infra.mk

.PHONY: infra-prepare infra-sources-status infra-audit infra-activate infra infra-status infra-check infra-promote infra-rollback infra-migrate infra-cache-status infra-cache-purge

infra-prepare:
	@echo "=================================================="
	@echo "🏗️ PREPARING MONTHLY INFRA SOURCES (OSM + GTFS + P90 DATE ELECTION) [GLOBAL-ARC-32]..."
	@echo "=================================================="
	@CMD="python tools/prepare_infra_sources.py --build$(if $(drop), --drop \"$(drop)\",)$(if $(filter 1 true TRUE yes,$(force)), --force,)"; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Infra prepared sources build completed."

infra-sources-status:
	@CMD="python tools/prepare_infra_sources.py --status$(if $(drop), --drop \"$(drop)\",)"; \
	$(EXEC_SH) "$$CMD"

infra-audit:
	@CMD="python tools/prepare_infra_sources.py --audit$(if $(drop), --drop \"$(drop)\",)$(if $(profile), --profile \"$(profile)\",)"; \
	$(EXEC_SH) "$$CMD"

infra:
	@echo "=================================================="
	@echo "🏗️  RUNNING GEO ETL INFRA DAG..."
	@echo "=================================================="
	@$(EXEC_PY) main.py --dag infra

infra-activate:
	@STAGES="$(if $(stages),$(stages),$(aliases))"; \
	if [ -z "$$STAGES" ]; then echo "❌ Usage : make infra-activate stages=\"0-40\" [drop=YYYY-MM-DD] [toi=...] [profile=...] [osm_release=...] [gtfs_release=...]"; exit 1; fi; \
	CMD="python tools/toggle_aliases.py --dag infra --stages \"$$STAGES\""; \
	if [ -n "$(drop)" ]; then CMD="$$CMD --drop \"$(drop)\""; fi; \
	if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
	if [ -n "$(profile)" ]; then CMD="$$CMD --gtfs-profile \"$(profile)\""; fi; \
	if [ -n "$(osm_release)" ]; then CMD="$$CMD --osm-release \"$(osm_release)\""; fi; \
	if [ -n "$(gtfs_release)" ]; then CMD="$$CMD --gtfs-release \"$(gtfs_release)\""; fi; \
	$(EXEC_SH) "$$CMD"

infra-status:
	@$(EXEC_PY) tools/build_transit_baseline.py --infra-status

infra-check:
	@echo "=================================================="
	@echo "🔍 CHECKING INFRA MANIFESTS, ACTIVE SYMLINK & VALHALLA MULTIMODAL HEALTH [REG-VAL-06] [GLOBAL-ARC-52]..."
	@echo "=================================================="
	@$(EXEC_PY) tools/build_transit_baseline.py --infra-check
	@echo "✅ Infra manifests, active symlink & Valhalla multimodal probes OK."

infra-promote:
	@TARGET="$(if $(profile),$(profile),$(rev))"; \
	if [ -z "$$TARGET" ]; then echo "❌ Usage : make infra-promote profile=<profile_id> | rev=<REV_*>"; exit 1; fi; \
	echo "=================================================="; \
	echo "🚀 PROMOTING INFRA PROFILE/REVISION: $$TARGET [REG-VAL-11] [GLOBAL-ARC-52]..."; \
	echo "=================================================="; \
	$(EXEC_PY) tools/build_transit_baseline.py --infra-promote "$$TARGET"
	@echo "✅ Infra promotion completed."

infra-rollback:
	@echo "=================================================="
	@echo "⏪ ROLLING BACK INFRA REVISION$(if $(rev), TO $(rev), (previous_revision_id)) [REG-VAL-11] [GLOBAL-ARC-52]..."
	@echo "=================================================="
	@$(EXEC_PY) tools/build_transit_baseline.py --infra-rollback$(if $(rev), "$(rev)",)
	@echo "✅ Infra rollback completed."

infra-migrate:
	@echo "=================================================="
	@echo "🔄 MIGRATING INFRA DISK LAYOUT TO data/infra/ (infra_v2 / infra_v3 / h3_res6_v1) [REG-VAL-11]..."
	@echo "=================================================="
	@CMD="python tools/migrate_infra_layout.py$(if $(filter 1 true TRUE yes,$(to_v3)), --to-v3,)$(if $(filter 1 true TRUE yes,$(to_h3_res6)), --to-h3-res6,)$(if $(legacy_hash), --legacy-hash \"$(legacy_hash)\",)$(if $(filter 1 true TRUE yes,$(dry_run)), --dry-run,)$(if $(filter 1 true TRUE yes,$(rollback)), --rollback,)"; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Infra disk layout operation completed."

infra-cache-status:
	@CMD="python tools/build_transit_baseline.py --infra-cache-status$(if $(profile), --profile \"$(profile)\",)$(if $(toi), --toi \"$(toi)\",)"; \
	$(EXEC_SH) "$$CMD"

infra-cache-purge:
	@echo "=================================================="
	@echo "🧹 SELECTIVE H3 RES 6 VALHALLA CACHE PURGE [REG-VAL-11] [GLOBAL-ARC-52]..."
	@echo "=================================================="
	@CMD="python tools/build_transit_baseline.py --infra-cache-purge$(if $(h3_res6), --h3-res6 \"$(h3_res6)\",)$(if $(profile), --profile \"$(profile)\",)$(if $(table), --table \"$(table)\",)$(if $(filter 1 true TRUE yes,$(all)), --all,)$(if $(filter 1 true TRUE yes,$(dry_run)), --dry-run,)"; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Selective Valhalla cache purge completed."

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
