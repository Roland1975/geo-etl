# makefiles/04_dag_exports.mk

.PHONY: exports exp-activate exp-docs sandbox-build sandbox-validate

# Purpose: Run the EXPORTS commercial packaging DAG (main.py --dag exports)
# Examples:
#   make exports
#   make exports && make audit-parquet-meta dag=exports fail_on_error=1
exports:
	@echo "=================================================="
	@echo "🚀 [GLOBAL-ARC-52] RUNNING GEO ETL EXPORTS DAG..."
	@echo "=================================================="
	@$(EXEC_PY) main.py --dag exports

# Purpose: Generate dynamic EXPORTS override.ini for stages 10-40 and parent ISO capsule or pin:{release|latest}/iso
# Examples:
#   make exp-activate stages="10-40"
#   make exp-activate stages="10-40" parent_run=pin:latest/iso
#   make exp-activate stages="40" parent_run=pin:v1.03/iso
#   make exp-activate stages="10-40" parent_run=pin:v1.03/iso catalog_version=v1.03.01
#   make exp-activate stages="30-40" parent_run=pin:latest/iso map_view="dr_sample_brussels_free:sample_m1:4.34000,50.80500,4.38000,50.82500"
exp-activate:
	@STAGES="$(if $(stages),$(stages),$(aliases))"; \
	if [ -z "$$STAGES" ]; then echo "❌ Usage: make exp-activate stages=\"10-40\" [parent_run=<ISO_*|pin:latest/iso|pin:vX.XX/iso>] [toi=...] [dataset=...] [release=...] [map_view=...] [catalog_version=...]"; exit 1; fi; \
	PARENT="$(if $(parent_run),$(parent_run),pin:latest/iso)"; \
	CMD="python tools/toggle_aliases.py --dag exports --stages \"$$STAGES\" --parent-run \"$$PARENT\""; \
	if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
	if [ -n "$(dataset)" ]; then CMD="$$CMD --dataset \"$(dataset)\""; fi; \
	if [ -n "$(release)" ]; then CMD="$$CMD --release \"$(release)\""; fi; \
	if [ -n "$(map_view)" ]; then CMD="$$CMD --map-view \"$(map_view)\""; fi; \
	if [ -n "$(catalog_version)" ]; then CMD="$$CMD --catalog-version \"$(catalog_version)\""; fi; \
	$(EXEC_SH) "$$CMD"

# Purpose: Rebuild EXPORTS documentation, SQL catalogs, SVG minimaps and HTML portal incrementally (stages 30-40)
# Examples:
#   make exp-docs
#   make exp-docs parent_run=pin:latest/iso
#   make exp-docs parent_run=pin:v1.03/iso catalog_version=v1.03.01
#   make exp-docs map_view="dr_sample_brussels_free:sample_m1:4.34000,50.80500,4.38000,50.82500"
exp-docs:
	@PARENT="$(if $(parent_run),$(parent_run),pin:latest/iso)"; \
	CMD="python tools/toggle_aliases.py --dag exports --stages \"30-40\" --parent-run \"$$PARENT\""; \
	if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
	if [ -n "$(dataset)" ]; then CMD="$$CMD --dataset \"$(dataset)\""; fi; \
	if [ -n "$(release)" ]; then CMD="$$CMD --release \"$(release)\""; fi; \
	if [ -n "$(map_view)" ]; then CMD="$$CMD --map-view \"$(map_view)\""; fi; \
	if [ -n "$(catalog_version)" ]; then CMD="$$CMD --catalog-version \"$(catalog_version)\""; fi; \
	$(EXEC_SH) "$$CMD" && $(EXEC_PY) main.py --dag exports

# Purpose: Build the ephemeral offline geo-sandbox validation image (Dockerfile.sandbox, profile sandbox)
# Examples:
#   make sandbox-build
#   make sandbox-build && make sandbox-validate run=pin:latest/exports
sandbox-build:
	@echo "=================================================="
	@echo "🐳 [REG-EXP-04] BUILDING EPHEMERAL GEO-SANDBOX IMAGE..."
	@echo "=================================================="
	@docker compose $(if $(DOCKER_ENV),--project-directory /app -f /app/docker-compose.yml,) --profile sandbox build geo-sandbox

# Purpose: Run the offline per-portal 5-gate geo-sandbox validator via DooD on an EXPORTS run, pin:{release|latest}/exports, or release_dir
# Examples:
#   make sandbox-validate run=EXP_20261213T100000_2026-11-18.0_benelux_fr_de_v1.0
#   make sandbox-validate run=pin:latest/exports portals=datarade gates=1a,4,5 sample_only=1
#   make sandbox-validate release_dir=data/runs/exports/EXP_20261213T100000_2026-11-18.0_benelux_fr_de_v1.0/release_v1.0 portals=datarade gates=all sample_only=1
sandbox-validate:
	@if [ -z "$(run)$(release_dir)" ]; then echo "❌ Usage: make sandbox-validate run=<EXP_*|pin:latest/exports|pin:vX.XX/exports> | release_dir=<path> [portals=datarade] [gates=all] [sample_only=1] [out_dir=...] [timeout=180]"; exit 1; fi
	@$(EXEC_PY) core/mixins/exp_validate_sandbox_and_publish/mixin_exp_sandbox_commands.py \
		--run "$(run)" \
		--release-dir "$(release_dir)" \
		--portals "$(portals)" \
		--gates "$(gates)" \
		--sample-only "$(sample_only)" \
		--out-dir "$(out_dir)" \
		--timeout "$(timeout)"
