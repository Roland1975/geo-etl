# makefiles/01_dag_overture.mk

.PHONY: overture-activate overture overture-status overture-check overture-schema-check overture-diff overture-promote overture-rollback overture-bootstrap audit-overture

# Purpose: Run the OVERTURE DAG (Fetch, Validate, Diff, Divisions, Profiles, Roads, Morphology, Origins, Targets 0-60)
# Examples:
#   make overture
#   make overture && make overture-status
overture:
	@echo "=================================================="
	@echo "🌍 RUNNING GEO ETL OVERTURE DAG (STAGES 0-60)..."
	@echo "=================================================="
	@$(EXEC_PY) main.py --dag overture

# Purpose: Run remote Overture schema pre-flight (unless skip_schema_check=1) and generate OVERTURE DAG override.ini
# Examples:
#   make overture-activate stages="0-60" release=2026-11-18.0 dataset=brussels
#   make overture-activate stages="30-60" release=2026-11-18.0 dataset=benelux_border_corridor skip_schema_check=1
#   make overture-activate stages="0" release=2026-11-18.0 dataset=benelux_border_corridor lean=1
overture-activate:
	@STAGES="$(if $(stages),$(stages),$(aliases))"; \
	if [ -z "$$STAGES" ]; then echo "❌ Usage: make overture-activate stages=\"0-60\" [release=...] [dataset=...] [baseline=...] [lean=1] [skip_schema_check=1]"; exit 1; fi; \
	$(if $(filter 1 true TRUE yes,$(skip_schema_check)),echo "⚠️ Skipping remote Overture schema pre-flight (skip_schema_check=1).";,PREFLIGHT_CMD="python tools/discover_sources.py --overture-schema-check$(if $(release), --release \"$(release)\",)$(if $(dataset), --dataset \"$(dataset)\",)$(if $(baseline), --baseline \"$(baseline)\",)"; $(EXEC_SH) "$$PREFLIGHT_CMD" || exit $$?;) \
	CMD="python tools/toggle_aliases.py --dag overture --stages \"$$STAGES\"$(if $(release), --release \"$(release)\",)$(if $(dataset), --dataset \"$(dataset)\",)$(if $(filter 1 true TRUE yes,$(lean)), --lean,)"; \
	$(EXEC_SH) "$$CMD"

fetch-overture:
	@echo "⚠️ DEPRECATED: Use 'make overture-activate stages=\"0\" [release=...] [dataset=...] [lean=1] && make overture' instead."
	@$(MAKE) --no-print-directory overture-activate stages="0" $(if $(release),release="$(release)",) $(if $(dataset),dataset="$(dataset)",) $(if $(filter 1 true TRUE yes,$(lean)),lean=1,) && $(MAKE) --no-print-directory overture

# Purpose: Display overture_v3 manifest, active_release, derived stores, revisions, symlink, and local releases
# Examples:
#   make overture-status
#   make overture-status && make overture-check
overture-status:
	@$(EXEC_PY) tools/overture_admin.py --overture-status

# Purpose: Run Fail-Fast check of overture_v3 manifest, active symlink, Bronze Parquets, and derived stores
# Examples:
#   make overture-check
#   make overture-check release=2026-11-18.0 dataset=brussels
overture-check:
	@echo "=================================================="
	@echo "🔍 CHECKING OVERTURE overture_v3 MANIFESTS, ACTIVE SYMLINK & DERIVED STORES [REG-DL-03] [GLOBAL-ARC-14]..."
	@echo "=================================================="
	@CMD="python tools/overture_admin.py --overture-check$(if $(release), --release \"$(release)\",)$(if $(dataset), --dataset \"$(dataset)\",)"; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Overture overture_v3 manifests, active symlink & derived stores OK."

# Purpose: Run remote Overture STAC + O(1) S3 Arrow footer schema diff & DuckDB LIMIT 0 dry-probe
# Examples:
#   make overture-schema-check
#   make overture-schema-check release=latest dataset=brussels baseline=active
overture-schema-check:
	@echo "=================================================="
	@echo "🛰️  RUNNING REMOTE OVERTURE STAC & ARROW SCHEMA PRE-FLIGHT [TOOL-DEVEX-10] [REG-DL-03]..."
	@echo "=================================================="
	@CMD="python tools/discover_sources.py --overture-schema-check$(if $(release), --release \"$(release)\",)$(if $(dataset), --dataset \"$(dataset)\",)$(if $(baseline), --baseline \"$(baseline)\",)$(if $(report_out), --report-out \"$(report_out)\",)"; \
	$(EXEC_SH) "$$CMD"

# Purpose: Display or compute schema and volume diff summary between two Overture releases
# Examples:
#   make overture-diff
#   make overture-diff release=2026-11-18.0 baseline=2026-10-21.0 dataset=brussels
overture-diff:
	@CMD="python tools/overture_admin.py --overture-diff$(if $(release), --release \"$(release)\",)$(if $(baseline), --baseline \"$(baseline)\",)$(if $(dataset), --dataset \"$(dataset)\",)"; \
	$(EXEC_SH) "$$CMD"

# Purpose: Atomically promote a validated Overture release (and optional OVERTURE_* derived capsule) to active symlink (run overture-diff first)
# Examples:
#   make overture-promote release=2026-11-18.0 dataset=brussels
#   make overture-promote release=2026-11-18.0 dataset=brussels run=OVERTURE_20261222T120000_2026-11-18.0_brussels
#   make overture-promote release=2026-11-18.0 force_warn=1
overture-promote:
	@if [ -z "$(release)" ]; then echo "❌ Usage: make overture-promote release=<release> [dataset=...] [run=OVERTURE_*] [force_warn=1]"; exit 1; fi
	@echo "=================================================="
	@echo "🚀 PROMOTING OVERTURE RELEASE: $(release) [REG-DL-03] [GLOBAL-ARC-52]..."
	@echo "=================================================="
	@CMD="python tools/overture_admin.py --overture-promote --release \"$(release)\"$(if $(dataset), --dataset \"$(dataset)\",)$(if $(run), --run \"$(run)\",)$(if $(filter 1 true TRUE yes,$(force_warn)), --force-warn,)$(if $(filter 1 true TRUE yes,$(sync_ini)), --sync-ini,)"; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Overture release promotion completed."

# Purpose: Perform O(1) rollback of the active Overture pointer to a previous revision
# Examples:
#   make overture-rollback
#   make overture-rollback rev=OVERTURE_REV_20261207
overture-rollback:
	@echo "=================================================="
	@echo "⏪ ROLLING BACK OVERTURE REVISION$(if $(rev), TO $(rev), (previous_revision_id)) [REG-DL-03] [GLOBAL-ARC-52]..."
	@echo "=================================================="
	@CMD="python tools/overture_admin.py --overture-rollback$(if $(rev), --rev \"$(rev)\",)$(if $(filter 1 true TRUE yes,$(sync_ini)), --sync-ini,)"; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Overture rollback completed."

# Purpose: Bootstrap overture_v3 manifests from existing raw and derived Overture release directories on disk
# Examples:
#   make overture-bootstrap dry_run=1
#   make overture-bootstrap release=2026-11-18.0
overture-bootstrap:
	@echo "=================================================="
	@echo "🌱 BOOTSTRAPPING OVERTURE overture_v3 MANIFESTS [REG-DL-03]..."
	@echo "=================================================="
	@CMD="python tools/overture_admin.py --overture-bootstrap$(if $(release), --release \"$(release)\",)$(if $(filter 1 true TRUE yes,$(dry_run)), --dry-run,)"; \
	$(EXEC_SH) "$$CMD"
	@echo "✅ Overture bootstrap completed."

# Purpose: Audit raw Overture Data Lake Parquet schemas, row counts, and sample records
# Examples:
#   make audit-overture
#   make audit-overture release=2026-11-18.0 dataset=brussels samples=5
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
