# makefiles/03_qa_release.mk

tree ?= 0

.PHONY: help check-q check-fast check-footprint audit-workspace audit-fractal budget capsule-inspect sql-probe impact schema-probe test doc export tree export-validate release clean clean-overrides update-paths

help:
	@echo "================================================================================"
	@echo "📖 GEO-ETL MAKEFILE COMMAND REFERENCE"
	@echo "================================================================================"
	@echo "  make help                     : Display this Makefile command reference"
	@echo "  make etl [dag=...]            : Run the active GEO-ETL pipeline ([dag=iso|infra|overture])"
	@echo "  make etl-activate stages=\"...\": Generate dynamic override.ini (stages, dag, toi, release, dataset, profile)"
	@echo "  make toi-select toi=<slug>    : Detect n intersecting countries & arbitrate k->k CSV cascade ([countries=BE,LU] [dataset=...] [apply=1])"
	@echo "  make infra                    : Run the INFRA compilation DAG (GTFS, Baseline, Valhalla, Swap, Isochrones)"
	@echo "  make infra-activate stages=.. : Generate INFRA override.ini (stages, drop, toi, profile, osm_release, gtfs_release)"
	@echo "  make overture                 : Run the OVERTURE Bronze DAG (Fetch, Validate Contracts, Diff & Audit)"
	@echo "  make overture-activate stages=..: Generate OVERTURE override.ini (stages, release, dataset, lean=1)"
	@echo "  make overture-status          : Display overture_v1 manifest, active_release, revisions, symlink & local releases"
	@echo "  make overture-check           : Fail-Fast check of overture_v1 manifest, active symlink & Stage 00 Bronze Parquets ([release=...] [dataset=...])"
	@echo "  make overture-diff            : Display or compute Overture diff summary ([release=...] [baseline=...] [dataset=...])"
	@echo "  make overture-promote         : Atomically promote a validated Overture release (release=<rel> [dataset=...] [force_warn=1] [sync_ini=1])"
	@echo "  make overture-rollback [rev=..]: O(1) rollback of active Overture pointer to previous_revision_id or explicit rev=<OVERTURE_REV_*> ([sync_ini=1])"
	@echo "  make overture-bootstrap       : Bootstrap overture_v1 manifests from existing disk ([release=...] [dry_run=1])"
	@echo "  make infra-prepare            : Compile monthly raw->infra prepared sources (OSM BBOX clip/merge, GTFS dedup, P90 date election) ([drop=YYYY-MM-DD] [force=1])"
	@echo "  make infra-sources-status     : Display compiled infra prepared manifest, elected reference date, symlink & sources ([drop=YYYY-MM-DD])"
	@echo "  make infra-audit              : Read-only pre-flight audit of raw monthly drop (OSM/GTFS, profiles, dry-run hashes & H3 Res 6 plan) ([drop=YYYY-MM-DD] [profile=<id>])"
	@echo "  make infra-status             : Display infra_v3 manifests, revisions, active symlink, Parquet volumes & Valhalla health"
	@echo "  make infra-check              : Fail-Fast check of infra_v3 manifests, profile cache, symlink & live Valhalla probes"
	@echo "  make infra-promote            : Atomically promote a compiled infra_v3 profile or revision (profile=<id> | rev=<REV_*>)"
	@echo "  make infra-rollback [rev=...] : O(1) rollback of active INFRA pointer to previous_revision_id or explicit rev=<REV_*>"
	@echo "  make infra-cache-status       : Display H3 Res 6 Valhalla cache status & TOI coverage ([profile=...] [toi=...])"
	@echo "  make infra-cache-purge        : Selectively purge H3 Res 6 Valhalla cache ([h3_res6=...] [profile=...] [table=...] [all=1] [dry_run=1])"
	@echo "  make check-q                  : Run 4/4 QA Tollgate (1. WORKSPACE, 2. FRACTAL, 3. MYPY, 4. PYTEST)"
	@echo "  make check-fast [files=..] [k=..]: Run fast Fail-Fast QA loop (headers, dirty fractal, dirty workspace AST, targeted mypy, filtered pytest)"
	@echo "  make check-footprint [toi=..] : Verify I1..I9 SSOT CSV footprint & k<->k country/PBF/GTFS bijection ([toi=<slug>])"
	@echo "  make audit-workspace [clean=1]: Audit workspace integrity, headers, AST mixins, CSV sovereignty & repo tree drift"
	@echo "  make audit-fractal            : Audit fractal ceilings ([prod=.. sql=.. tool=.. test=.. ini=.. files=.. all=1])"
	@echo "  make budget [files=\"...\"]     : Run fractal & AST def budget check on dirty and NEAR>=85% files"
	@echo "  make capsule-inspect          : Inspect Time Capsule telemetry_*.parquet, Parquets & ASCII alerts ([run=...] [dag=...] [stage=...] [compare=...] [full=1] [logs=1])"
	@echo "  make sql-probe                : Probe static & EXPLAIN (FORMAT JSON) SQL join plans ([stage=...|all] [sql=...] [run=...] [sample_blocks=...] [analyze=1])"
	@echo "  make impact target=<...>      : Trace static AST/SQL/Config/SSOT/Test impact for a file, symbol, or [TAG] ([max_bytes=4096])"
	@echo "  make schema-probe stage=<id>  : Probe O(1) Parquet metadata/schema, audit_*.parquet & report alerts ([run=...] [dag=...] [max_bytes=4096])"
	@echo "  make test [k=\"...\"]           : Run workspace audit, mypy, and pytest (filtered by k)"
	@echo "  make view [h3=...] [geojson=]: Launch QA GeoJSON Visual Debugger CLI (tools/qa_viewer.py)"
	@echo "  make doc run=data/runs/<ISO|INFRA|OVERTURE>_... : Regenerate Time Capsule HTML & Markdown docs ([v=vX.XX] [preserve_yaml=1])"
	@echo "  make audit-overture           : Audit raw Overture Data Lake schemas & samples ([release=...] [dataset=...] [samples=...])"
	@echo "  make infra-migrate            : Lossless migration to data/infra/ layout ([to_v3=1] [to_h3_res6=1] [legacy_hash=...] [dry_run=1] [rollback=1])"
	@echo "  make batch-plan ids=\"...\"     : Plan & auto-start/queue batch ([lot=N] [runs=\"...\"] [bg=0|1] [resume=1] [reinv=1] [inv_model=...] [run_model=...] [model=...] [effort=...])"
	@echo "  make batch-cancel lot=...     : Cancel a QUEUED batch (<batch_id|lotN|N>), remove its directory and print [REPLAY COMMAND] (rejects RUNNING)"
	@echo "  make batch-stop               : Stop active batch worker (SIGTERM/SIGKILL) and mark RUNNING batch ABORTED"
	@echo "  make batch-update lot=.. status=..: Update one or more non-active lots (incl. ARCHIVED -> data/batches/_archive/) in batch_queue.parquet"
	@echo "  make batch-delete lot=\"...\"   : Atomically delete one or more non-active lots (active or archived) and print [REPLAY COMMAND]"
	@echo "  make batch-archive lot=\"X-Y\"  : Archive non-RUNNING lots (all statuses) to data/batches/_archive/ without touching docs/missions/ ([dry_run=1])"
	@echo "  make batch-status [lot=\"...\"] : Display 10 recent lots or filtered multi-lot status/details ([lot=\"48,49,50\"], DURATION_M)"
	@echo "  make batch-tail [lot=...]     : Follow live logs of the active or targeted batch lot ([lot=<batch_id|lotN|N>])"
	@echo "  make batch-export-reports     : Export status, details & final reports ([lot=\"48,49,50\"] [out=...], default: last finished lot, DURATION_M)"
	@echo "  make export [options]         : Export codebase or directory tree via tools/export_codebase.py"
	@echo "                                  Options: [v=vX.XX] [tree=0|1] [all=1] [yaml=1]"
	@echo "                                           [incl=\"dir1,file2\"] [excl=\"pat1,pat2\"] [out=\"path\"]"
	@echo "                                  - tree=0 (default): full archive -> tmp/export_geo-etl_full_<v>.txt"
	@echo "                                  - tree=1          : --tree-only -> tmp/repo_tree.txt (orthogonal to incl/excl/yaml/all)"
	@echo "  make tree [options]           : Shortcut for '\$$(MAKE) export tree=1 all=1' -> tmp/repo_tree.txt"
	@echo "                                  Enumerates the full repository (YAML/specs, contracts, CSV, INI, code, tests/)"
	@echo "                                  Overridable with filters, e.g.: make tree incl=\"docs/v\$${VERSION}/yaml,core/sql\""
	@echo "  make export-validate          : Stream run validation bundle -> tmp/validation_<run_id>.txt ([run=...] [dag=...] [incl=...])"
	@echo "  make release m=\"...\" [v=vX.XX]: Create a versioned release commit & tag via tools/release.sh"
	@echo "  make clean                    : Clean caches (__pycache__, mypy, pytest) and non-canonical tmp/ residues (preserves repo_tree & reports)"
	@echo "  make clean-overrides          : Remove dynamic override/*_override.ini files (preserves override/.gitkeep)"
	@echo "  make update-paths v=vX.XX     : Rewrite internal docs/vX.XX/ version paths inside docs/\$$(v)/"
	@echo "================================================================================"

check-q:
	@$(EXEC_PY) tools/check_qa.py

check-fast:
	@$(EXEC_PY) tools/check_qa.py --fast \
		$(if $(files),--files "$(files)",) \
		$(if $(k),--k "$(k)",)

check-footprint:
	@$(EXEC_PY) tools/toi_country_selector.py --check-footprint $(if $(toi),--toi "$(toi)",)

audit-workspace:
	@echo "=================================================="
	@echo "🔍 [GLOBAL-ARC-31] AUDITING WORKSPACE INTEGRITY..."
	@echo "=================================================="
	@$(EXEC_PY) tools/audit_workspace.py $(if $(filter 1 true TRUE yes,$(clean)),--clean,)

audit-fractal:
	@echo "=================================================="
	@echo "📐 [GLOBAL-ARC-31] AUDITING FRACTAL LINE CEILINGS..."
	@echo "=================================================="
	@$(EXEC_PY) tools/audit_fractal.py \
		$(if $(prod),--prod "$(prod)",) \
		$(if $(sql),--sql "$(sql)",) \
		$(if $(tool),--tool "$(tool)",) \
		$(if $(test),--test "$(test)",) \
		$(if $(ini),--ini "$(ini)",) \
		$(if $(files),--files "$(files)",) \
		$(if $(filter 1 true TRUE yes,$(all)),--all,)

audit_fractal: audit-fractal

budget:
	@$(EXEC_PY) tools/audit_fractal.py --dirty $(if $(files),--files "$(files)",)

capsule-inspect:
	@$(EXEC_PY) tools/inspect_capsule.py \
		$(if $(run),--run "$(run)",) \
		$(if $(dag),--dag "$(dag)",) \
		$(if $(stage),--stage "$(stage)",) \
		$(if $(compare),--compare "$(compare)",) \
		$(if $(filter 1 true TRUE yes,$(full)),--full,) \
		$(if $(filter 1 true TRUE yes,$(logs)),--logs,)

sql-probe:
	@$(EXEC_PY) tools/sql_probe.py \
		$(if $(sql),--sql "$(sql)",) \
		$(if $(stage),--stage "$(stage)",) \
		$(if $(run),--run "$(run)",) \
		$(if $(sample_blocks),--sample-blocks "$(sample_blocks)",) \
		$(if $(filter 1 true TRUE yes,$(analyze)),--analyze,)

impact:
	@if [ -z "$(target)" ]; then echo "❌ Usage : make impact target=<path|symbol|TAG> [max_bytes=4096]"; exit 1; fi
	@$(EXEC_PY) tools/impact_graph.py --target "$(target)" $(if $(max_bytes),--max-bytes "$(max_bytes)",)

schema-probe:
	@if [ -z "$(stage)" ]; then echo "❌ Usage : make schema-probe stage=<stage_id> [run=...] [dag=...] [max_bytes=4096]"; exit 1; fi
	@$(EXEC_PY) tools/schema_probe.py --stage "$(stage)" \
		$(if $(run),--run "$(run)",) \
		$(if $(dag),--dag "$(dag)",) \
		$(if $(max_bytes),--max-bytes "$(max_bytes)",)

test:
	@echo "=================================================="
	@echo "🔍 [GLOBAL-ARC-31] AUDITING WORKSPACE INTEGRITY..."
	@$(EXEC_PY) tools/audit_workspace.py
	@echo "🔍 [GLOBAL-ARC-24] RUNNING MYPY STATIC ANALYSIS..."
	@$(EXEC_PY) -m mypy config core executors tests tools main.py
	@echo "🧪 RUNNING PYTEST TEST SUITE..."
	@if [ -n "$(k)" ]; then \
		echo "🎯 Filtrage sur le mot-clé : $(k)"; \
		$(EXEC_PY) -m pytest -p no:sugar -q --tb=short --no-header tests/ -k "$(k)"; \
	else \
		$(EXEC_PY) -m pytest -p no:sugar -q --tb=short --no-header tests/; \
	fi

doc:
	@RUN_DIR="$(if $(run),$(run),$(r))"; \
	if [ -z "$$RUN_DIR" ]; then echo "❌ Usage : make doc run=data/runs/ISO_XXXXXX [v=vX.XX] [preserve_yaml=1] (or r=...)"; exit 1; fi; \
	$(EXEC_PY) tools/generate_docs.py $(if $(v),"$(v)",) --run-dir "$$RUN_DIR" $(if $(filter 1 true TRUE yes,$(preserve_yaml)),--preserve-yaml,)

export:
	@$(EXEC_PY) tools/export_codebase.py \
		$(if $(v),"$(v)",) \
		$(if $(filter 1 true TRUE yes,$(yaml)),--include-yaml,) \
		$(if $(filter 1 true TRUE yes,$(all)),--all,) \
		$(if $(incl),--incl "$(incl)",$(if $(inc),--incl "$(inc)",)) \
		$(if $(excl),--excl "$(excl)",) \
		$(if $(filter 1 true TRUE yes,$(tree)),--tree-only,) \
		$(if $(out),--out "$(out)",$(if $(filter 1 true TRUE yes,$(tree)),--out "tmp/repo_tree.txt",))

tree:
	@$(MAKE) --no-print-directory export tree=1 all=$(if $(all),$(all),1)

export-validate:
	@echo "=================================================="
	@echo "📋 EXPORTING RUN VALIDATION BUNDLE..."
	@echo "=================================================="
	@CMD="python tools/export_validate.py"; \
	if [ -n "$(run)" ]; then CMD="$$CMD --run \"$(run)\""; fi; \
	if [ -n "$(dag)" ]; then CMD="$$CMD --dag \"$(dag)\""; fi; \
	if [ -n "$(incl)" ]; then CMD="$$CMD --incl \"$(incl)\""; fi; \
	$(EXEC_SH) "$$CMD"

export_validate export_validation: export-validate

release:
	@if [ -z "$(m)" ]; then echo "❌ Usage : make release m=\"feat: message\" [v=vX.XX]"; exit 1; fi
	@$(EXEC_SH) "chmod +x tools/release.sh && ./tools/release.sh \"$(m)\" \"$(v)\""

clean:
	@echo "=================================================="
	@echo "🧹 CLEANING CACHES AND ARTIFACTS..."
	@echo "=================================================="
	rm -rf .mypy_cache .pytest_cache tmp/sessions tmp/agy_logs tmp/.active_session tmp/draft_* tmp/run_lot*.sh tmp/run_night_batch*.sh tmp/setup_lot*.sh tmp/create_lot*.sh tmp/*.md tmp/*.md__
	find . -type d -name "__pycache__" -exec rm -rf {} +
	@echo "✅ Environment cleaned."

clean-overrides:
	@echo "🧹 [GLOBAL-ARC-52] Removing dynamic override/*_override.ini files (preserving override/.gitkeep)..."
	rm -f override/*_override.ini
	@echo "✅ Dynamic overrides purged."

update-paths:
	@if [ -z "$(v)" ]; then echo "❌ Error: Variable 'v' (version) is required."; exit 1; fi
	@if [ ! -d "docs/$(v)" ]; then echo "❌ Error: Directory docs/$(v) does not exist."; exit 1; fi
	@echo "🔄 UPDATING PATHS TO docs/$(v)/"
	@$(EXEC_SH) "find docs/$(v) -type f -name '*.yaml' -exec sed -i -E 's|docs/v[0-9]+\.[0-9]+[a-z]?|docs/$(v)|g' {} + && find docs/$(v) -type f -name '*.txt' -exec sed -i -E 's|docs/v[0-9]+\.[0-9]+[a-z]?|docs/$(v)|g' {} +"
	@echo "✅ Files successfully updated in docs/$(v)/"

update_paths: update-paths
