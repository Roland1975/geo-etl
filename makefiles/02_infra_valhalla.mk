# makefiles/02_infra_valhalla.mk

.PHONY: infra-prepare infra-sources-status infra-audit audit-overture overture-status overture-check overture-diff overture-promote overture-rollback overture-bootstrap infra-status infra-check infra-promote infra-rollback infra-migrate infra-cache-status infra-cache-purge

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

fetch-overture:
	@echo "⚠️ DEPRECATED: Use 'make overture-activate stages=\"0\" [release=...] [dataset=...] [lean=1] && make overture' instead."
	@$(MAKE) --no-print-directory overture-activate stages="0" $(if $(release),release="$(release)",) $(if $(dataset),dataset="$(dataset)",) $(if $(filter 1 true TRUE yes,$(lean)),lean=1,) && $(MAKE) --no-print-directory overture

overture-status:
	@$(EXEC_PY) tools/overture_admin.py --overture-status

overture-check:
	@echo "=================================================="
	@echo "🔍 CHECKING OVERTURE MANIFESTS, ACTIVE SYMLINK & BRONZE PARQUETS [REG-DL-03] [GLOBAL-ARC-14]..."
	@echo "=================================================="
	@CMD="python tools/overture_admin.py --overture-check$(if $(release), --release \"$(release)\",)$(if $(dataset), --dataset \"$(dataset)\",)"; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Overture manifests, active symlink & Bronze Parquets OK."

overture-diff:
	@CMD="python tools/overture_admin.py --overture-diff$(if $(release), --release \"$(release)\",)$(if $(baseline), --baseline \"$(baseline)\",)$(if $(dataset), --dataset \"$(dataset)\",)"; \
	$(EXEC_SH) "$$CMD"

overture-promote:
	@if [ -z "$(release)" ]; then echo "❌ Usage : make overture-promote release=<release> [dataset=...] [force_warn=1] [sync_ini=1]"; exit 1; fi
	@echo "=================================================="
	@echo "🚀 PROMOTING OVERTURE RELEASE: $(release) [REG-DL-03] [GLOBAL-ARC-52]..."
	@echo "=================================================="
	@CMD="python tools/overture_admin.py --overture-promote --release \"$(release)\"$(if $(dataset), --dataset \"$(dataset)\",)$(if $(filter 1 true TRUE yes,$(force_warn)), --force-warn,)$(if $(filter 1 true TRUE yes,$(sync_ini)), --sync-ini,)"; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Overture release promotion completed."

overture-rollback:
	@echo "=================================================="
	@echo "⏪ ROLLING BACK OVERTURE REVISION$(if $(rev), TO $(rev), (previous_revision_id)) [REG-DL-03] [GLOBAL-ARC-52]..."
	@echo "=================================================="
	@CMD="python tools/overture_admin.py --overture-rollback$(if $(rev), --rev \"$(rev)\",)$(if $(filter 1 true TRUE yes,$(sync_ini)), --sync-ini,)"; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Overture rollback completed."

overture-bootstrap:
	@echo "=================================================="
	@echo "🌱 BOOTSTRAPPING OVERTURE overture_v1 MANIFESTS [REG-DL-03]..."
	@echo "=================================================="
	@CMD="python tools/overture_admin.py --overture-bootstrap$(if $(release), --release \"$(release)\",)$(if $(filter 1 true TRUE yes,$(dry_run)), --dry-run,)"; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Overture bootstrap completed."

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
