# makefiles/02_datalake_valhalla.mk

.PHONY: fetch-overture audit-overture infra-status infra-check infra-migrate prune-valhalla-cache prep-transit check-valhalla build-valhalla-isochrones build-valhalla start-valhalla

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

infra-status:
	@$(EXEC_PY) tools/build_transit_baseline.py --infra-status

infra-check:
	@echo "=================================================="
	@echo "🔍 CHECKING INFRA MANIFESTS, ACTIVE SYMLINK & VALHALLA MULTIMODAL HEALTH [REG-VAL-06] [GLOBAL-ARC-52]..."
	@echo "=================================================="
	@$(EXEC_PY) tools/build_transit_baseline.py --infra-check
	@echo "✅ Infra manifests, active symlink & Valhalla multimodal probes OK."

infra-migrate:
	@echo "=================================================="
	@echo "🔄 MIGRATING INFRA DISK LAYOUT TO data/infra/ (infra_v2) [REG-VAL-11]..."
	@echo "=================================================="
	@CMD="python tools/migrate_infra_layout.py"; \
	if [ -n "$(dry_run)" ]; then CMD="$$CMD --dry-run"; fi; \
	if [ -n "$(rollback)" ]; then CMD="$$CMD --rollback"; fi; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Infra disk layout operation completed."

prune-valhalla-cache:
	@echo "=================================================="
	@echo "🧹 PRUNING OBSOLETE VALHALLA PARQUET CACHE [REG-VAL-11]..."
	@echo "=================================================="
	@CMD="python tools/build_transit_baseline.py --prune-valhalla-cache"; \
	if [ -n "$(all)" ]; then CMD="$$CMD --prune-all"; fi; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Valhalla Parquet cache pruned."

# ==============================================================================
# DEPRECATED LEGACY WRAPPERS (delegating to the INFRA DAG [GLOBAL-ARC-52])
# ==============================================================================
prep-transit:
	@echo "⚠️ DEPRECATED: Use 'make infra-activate aliases=\"0,10\" && make infra' instead."
	@$(MAKE) --no-print-directory infra-activate aliases="0,10" && $(MAKE) --no-print-directory infra

check-valhalla:
	@echo "⚠️ DEPRECATED: Use 'make infra-check' instead."
	@$(MAKE) --no-print-directory infra-check

build-valhalla:
	@echo "⚠️ DEPRECATED: Use 'make infra-activate aliases=\"0,10,20,30\" && make infra' instead."
	@$(MAKE) --no-print-directory infra-activate aliases="0,10,20,30" && $(MAKE) --no-print-directory infra

start-valhalla:
	@echo "⚠️ DEPRECATED: Use 'make infra-activate aliases=\"30\" && make infra' instead."
	@$(MAKE) --no-print-directory infra-activate aliases="30" && $(MAKE) --no-print-directory infra

build-valhalla-isochrones:
	@echo "⚠️ DEPRECATED: Use 'make infra-activate aliases=\"40\" [toi=...] && make infra' instead."
	@if [ -n "$(modes)" ] || [ -n "$(origins)" ]; then \
		CMD="python tools/build_valhalla_isochrones.py"; \
		if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
		if [ -n "$(modes)" ]; then CMD="$$CMD --modes \"$(modes)\""; fi; \
		if [ -n "$(origins)" ]; then CMD="$$CMD --origins-parquet \"$(origins)\""; fi; \
		$(EXEC_SH) "$$CMD"; \
	else \
		$(MAKE) --no-print-directory infra-activate aliases="40" $(if $(toi),toi="$(toi)",) && $(MAKE) --no-print-directory infra; \
	fi
