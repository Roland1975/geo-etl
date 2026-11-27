# makefiles/01_dag_overture.mk

.PHONY: overture-activate overture overture-status overture-check overture-diff overture-promote overture-rollback overture-bootstrap audit-overture

overture:
	@echo "=================================================="
	@echo "🌍 RUNNING GEO ETL OVERTURE BRONZE DAG..."
	@echo "=================================================="
	@$(EXEC_PY) main.py --dag overture

overture-activate:
	@STAGES="$(if $(stages),$(stages),$(aliases))"; \
	if [ -z "$$STAGES" ]; then echo "❌ Usage : make overture-activate stages=\"0-20\" [release=...] [dataset=...] [lean=1]"; exit 1; fi; \
	CMD="python tools/toggle_aliases.py --dag overture --stages \"$$STAGES\"$(if $(release), --release \"$(release)\",)$(if $(dataset), --dataset \"$(dataset)\",)$(if $(filter 1 true TRUE yes,$(lean)), --lean,)"; \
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
