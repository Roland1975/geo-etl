# makefiles/04_dag_exports.mk

.PHONY: exports exp-activate sandbox-build sandbox-validate

# Purpose: Run the EXPORTS commercial packaging DAG (main.py --dag exports)
# Examples:
#   make exports
#   make exports && make audit-parquet-meta dag=exports fail_on_error=1
exports:
	@echo "=================================================="
	@echo "🚀 [GLOBAL-ARC-52] RUNNING GEO ETL EXPORTS DAG..."
	@echo "=================================================="
	@$(EXEC_PY) main.py --dag exports

# Purpose: Generate dynamic EXPORTS override.ini for stages 10-40 and parent ISO capsule or pin:alias
# Examples:
#   make exp-activate stages="10-40" parent_run=ISO_20261212T125842_2026-11-18.0_benelux_border_corridor_benelux_fr_de
#   make exp-activate stages="10-40" parent_run=pin:commercial_v1_0
#   make exp-activate stages="40" parent_run=ISO_20261212T125842_2026-11-18.0_benelux_border_corridor_benelux_fr_de
exp-activate:
	@STAGES="$(if $(stages),$(stages),$(aliases))"; \
	if [ -z "$$STAGES" ]; then echo "❌ Usage: make exp-activate stages=\"10-40\" [parent_run=<ISO_*|pin:alias>] [toi=...] [dataset=...] [release=...]"; exit 1; fi; \
	CMD="python tools/toggle_aliases.py --dag exports --stages \"$$STAGES\""; \
	if [ -n "$(parent_run)" ]; then CMD="$$CMD --parent-run \"$(parent_run)\""; fi; \
	if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
	if [ -n "$(dataset)" ]; then CMD="$$CMD --dataset \"$(dataset)\""; fi; \
	if [ -n "$(release)" ]; then CMD="$$CMD --release \"$(release)\""; fi; \
	$(EXEC_SH) "$$CMD"

# Purpose: Build the ephemeral offline geo-sandbox validation image (Dockerfile.sandbox, profile sandbox)
# Examples:
#   make sandbox-build
#   make sandbox-build && make sandbox-validate run=pin:exports_v1
sandbox-build:
	@echo "=================================================="
	@echo "🐳 [REG-EXP-04] BUILDING EPHEMERAL GEO-SANDBOX IMAGE..."
	@echo "=================================================="
	@docker compose $(if $(DOCKER_ENV),--project-directory /app -f /app/docker-compose.yml,) --profile sandbox build geo-sandbox

# Purpose: Run the offline 5-gate geo-sandbox validator via DooD on an EXPORTS run, pin:alias, or release_dir
# Examples:
#   make sandbox-validate run=EXP_20261213T100000_2026-11-18.0_benelux_fr_de_v1.0
#   make sandbox-validate run=pin:exports_v1 gates=1a,2,4,5 sample_only=1
#   make sandbox-validate release_dir=data/exports/active gates=all sample_only=1
sandbox-validate:
	@if [ -z "$(run)$(release_dir)" ]; then echo "❌ Usage: make sandbox-validate run=<EXP_*|pin:alias> | release_dir=<path> [gates=all] [sample_only=1] [out_dir=...] [timeout=180]"; exit 1; fi
	@$(EXEC_PY) -c 'import sys; from pathlib import Path; from config.settings import load_config; from core.mixins.exp_validate_sandbox_and_publish import ExpSandboxDockerMixin; from core.utils.dag.dag_run_paths import resolve_run_dir; run_arg, rel_arg, gates_arg, sample_arg, out_arg, tmo_arg = sys.argv[1:7]; cfg = load_config(dag_name="exports"); cat_ver = str(cfg["exp_build_canonical_packs.catalog_version"]).strip().strip("\"").strip("\x27"); rel_dir = Path(rel_arg).resolve() if rel_arg else (resolve_run_dir(cfg, run_override=run_arg, dag_name="exports") / f"release_{cat_ver}").resolve(); run_dir = rel_dir.parent; val_out = Path(out_arg).resolve() if out_arg else (run_dir / "40_exp_validate_sandbox_and_publish" / "validation_out"); sample_on = (sample_arg.lower() in ("1", "true", "yes")) if sample_arg else bool(cfg["exp_validate_sandbox_and_publish.sandbox_sample_only"]); gates = gates_arg or str(cfg["exp_validate_sandbox_and_publish.sandbox_gates"]).strip(); tmo = int(tmo_arg) if tmo_arg else int(cfg["exp_validate_sandbox_and_publish.sandbox_notebook_timeout_sec"]); ExpSandboxDockerMixin.run_sandbox_docker(image=str(cfg["exp_validate_sandbox_and_publish.sandbox_image"]).strip(), uid_gid=str(cfg["exp_validate_sandbox_and_publish.sandbox_user"]).strip(), memory_limit=str(cfg["exp_validate_sandbox_and_publish.sandbox_memory_limit"]).strip(), cpus=cfg["exp_validate_sandbox_and_publish.sandbox_cpus"], release_dir=rel_dir, validation_out_dir=val_out, run_dir=run_dir, repo_root=Path.cwd(), gates=gates, sample_only=sample_on, notebook_timeout_sec=tmo)' "$(run)" "$(release_dir)" "$(gates)" "$(sample_only)" "$(out_dir)" "$(timeout)"
