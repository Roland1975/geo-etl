# makefiles/00_helpers.mk

.PHONY: help check-q check-fast audit-workspace audit-fractal budget test capsule-inspect capsule-audit capsule-widget runs-migrate metrics-summary metrics-forecast metrics-chart metrics-matrix sql-probe impact schema-probe audit-dead-refs audit-parquet-meta diff-brands-stratum doc export tree export-validate release clean clean-overrides batch-plan batch-cancel batch-stop batch-update batch-delete batch-archive batch-status batch-export-reports batch-tail om-read om-plan om-write om-lint

# Purpose: Display grouped Makefile command reference (use examples=1 for full usage examples)
# Examples:
#   make help
#   make help examples=1
help:
	@python3 tools/make_help.py $(if $(filter 1 true TRUE yes,$(examples)),--examples,)

# Purpose: Run full 4/4 QA Tollgate (1. WORKSPACE, 2. FRACTAL, 3. MYPY, 4. PYTEST)
# Examples:
#   make check-q
#   make check-q && make budget
check-q:
	@$(EXEC_PY) tools/check_qa.py

# Purpose: Run fast Fail-Fast QA loop on dirty or targeted files (< 4.5 s)
# Examples:
#   make check-fast
#   make check-fast files="tools/check_qa.py" k="TOOL_DEVEX_01"
check-fast:
	@$(EXEC_PY) tools/check_qa.py --fast \
		$(if $(files),--files "$(files)",) \
		$(if $(k),--k "$(k)",)

# Purpose: Audit workspace integrity, headers, AST mixins, CSV sovereignty, and repo tree drift
# Examples:
#   make audit-workspace
#   make audit-workspace clean=1
audit-workspace:
	@echo "=================================================="
	@echo "🔍 [GLOBAL-ARC-31] AUDITING WORKSPACE INTEGRITY..."
	@echo "=================================================="
	@$(EXEC_PY) tools/audit_workspace.py $(if $(filter 1 true TRUE yes,$(clean)),--clean,)

# Purpose: Audit fractal line ceilings across workspace categories or simulated limits
# Examples:
#   make audit-fractal
#   make audit-fractal all=1
#   make audit-fractal files="tools/check_qa.py" tool=250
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

# Purpose: Run fractal line and AST def budget check on dirty and NEAR >= 85% files
# Examples:
#   make budget
#   make budget files="tools/make_help.py tests/tool/devex_cli/mixin_devex_cli.py"
budget:
	@$(EXEC_PY) tools/audit_fractal.py --dirty $(if $(files),--files "$(files)",)

# Purpose: Inspect Time Capsule telemetry Parquets, stage outputs, ASCII alerts, and inter-run diffs
# Examples:
#   make capsule-inspect
#   make capsule-inspect run=ISO_20261127T113525_2026-10-21.0_brussels_brussels stage=35
#   make capsule-inspect run=<new_run_id> compare=<ref_run_id>
#   make capsule-inspect run=<new_run_id> compare=<ref_run_id> sample_size=100 strict_lineage=1
capsule-inspect:
	@$(EXEC_PY) tools/inspect_capsule.py \
		$(if $(run),--run "$(run)",) \
		$(if $(dag),--dag "$(dag)",) \
		$(if $(stage),--stage "$(stage)",) \
		$(if $(compare),--compare "$(compare)",) \
		$(if $(filter 1 true TRUE yes,$(full)),--full,) \
		$(if $(filter 1 true TRUE yes,$(logs)),--logs,) \
		$(if $(sample_size),--sample-size "$(sample_size)",) \
		$(if $(filter 1 true TRUE yes,$(strict_lineage)),--strict-lineage,)

# Purpose: Run Stage 52 wide_feature 5 blind-spot probes and generate standalone HTML/SVG audit report
# Examples:
#   make capsule-audit
#   make capsule-audit run=ISO_20261129T115136_2026-10-21.0_brussels_brussels
#   make capsule-audit run=<run_id> out=tmp/wide_blind_spots.html
capsule-audit:
	@$(EXEC_PY) tools/capsule_audit.py \
		$(if $(run),--run "$(run)",) \
		$(if $(out),--out "$(out)",) \
		$(if $(runs_dir),--runs-dir "$(runs_dir)",)

# Purpose: Generate standalone offline HTML5/SVG/JS explorer for an ISO Time Capsule (EPSG:3035, X-Ray 10..52 & *_cfg.csv)
# Examples:
#   make capsule-widget
#   make capsule-widget run=ISO_20261129T115136_2026-10-21.0_brussels_brussels
#   make capsule-widget run=<run_id> focus_h3=8c1fa4400000001 out=tmp/widget.html
capsule-widget:
	@$(EXEC_PY) tools/capsule_widget.py \
		$(if $(run),--run "$(run)",) \
		$(if $(out),--out "$(out)",) \
		$(if $(focus_h3),--focus-h3 "$(focus_h3)",) \
		$(if $(runs_dir),--runs-dir "$(runs_dir)",)

# Purpose: Atomically migrate flat data/runs/ capsules into data/runs/<dag>/ partitions and optionally purge stray run_* directories
# Examples:
#   make runs-migrate dry_run=1
#   make runs-migrate clean_strays=1
#   make runs-migrate runs_dir=data/runs dry_run=1 clean_strays=1
runs-migrate:
	@$(EXEC_PY) tools/migrate_runs_layout.py \
		$(if $(runs_dir),--runs-dir "$(runs_dir)",) \
		$(if $(filter 1 true TRUE yes,$(dry_run)),--dry-run,) \
		$(if $(filter 1 true TRUE yes,$(clean_strays)),--clean-strays,)

# Purpose: Display multi-DAG metrics registry unit costs, RAM peaks, and optional backfill
# Examples:
#   make metrics-summary
#   make metrics-summary backfill=1
#   make metrics-summary dag=iso profile=benelux_fr_de__gtfs_peak
metrics-summary:
	@$(EXEC_PY) tools/metrics_forecast.py --summary \
		$(if $(filter 1 true TRUE yes,$(backfill)),--backfill,) \
		$(if $(dag),--dag "$(dag)",) \
		$(if $(profile),--profile "$(profile)",) \
		$(if $(metrics_dir),--metrics-dir "$(metrics_dir)",) \
		$(if $(runs_dir),--runs-dir "$(runs_dir)",)

# Purpose: Extrapolate wall time, RAM, and disk across N H3 Res 6 tiles for 4 renewal scenarios
# Examples:
#   make metrics-forecast profile=benelux_fr_de__gtfs_peak
#   make metrics-forecast toi=brussels
#   make metrics-forecast tiles=1524 scenario=overture_only
metrics-forecast:
	@$(EXEC_PY) tools/metrics_forecast.py --forecast \
		$(if $(filter 1 true TRUE yes,$(backfill)),--backfill,) \
		$(if $(profile),--profile "$(profile)",) \
		$(if $(toi),--toi "$(toi)",) \
		$(if $(tiles),--tiles "$(tiles)",) \
		$(if $(scenario),--scenario "$(scenario)",) \
		$(if $(metrics_dir),--metrics-dir "$(metrics_dir)",) \
		$(if $(runs_dir),--runs-dir "$(runs_dir)",)

# Purpose: Generate standalone dark-mode HTML/SVG scaling and convergence charts from metrics registry
# Examples:
#   make metrics-chart
#   make metrics-chart toi=benelux_fr_de out=data/metrics/crescendo_dashboard.html
#   make metrics-chart border_runs="ref:ISO_...,k1:ISO_...,k2:ISO_...,k3:ISO_..."
metrics-chart:
	@$(EXEC_PY) tools/metrics_forecast.py --chart \
		$(if $(filter 1 true TRUE yes,$(backfill)),--backfill,) \
		$(if $(toi),--toi "$(toi)",) \
		$(if $(profile),--profile "$(profile)",) \
		$(if $(tiles),--tiles "$(tiles)",) \
		$(if $(out),--out "$(out)",) \
		$(if $(border_runs),--border-runs "$(border_runs)",) \
		$(if $(border_json),--border-json "$(border_json)",) \
		$(if $(metrics_dir),--metrics-dir "$(metrics_dir)",) \
		$(if $(runs_dir),--runs-dir "$(runs_dir)",)

# Purpose: Reconcile and export the 3x4 Crescendo campaign matrix Parquet and frozen Markdown report
# Examples:
#   make metrics-matrix
#   make metrics-matrix set="P1_A1:DONE:ISO_20261128T193734_2026-10-21.0_brussels_brussels"
#   make metrics-matrix backfill=1 out_md=data/metrics/crescendo_matrix_report.md
metrics-matrix:
	@$(EXEC_PY) tools/metrics_forecast.py --matrix \
		$(if $(filter 1 true TRUE yes,$(backfill)),--backfill,) \
		$(if $(set),--set-cell "$(set)",) \
		$(if $(out_md),--out-md "$(out_md)",) \
		$(if $(metrics_dir),--metrics-dir "$(metrics_dir)",) \
		$(if $(runs_dir),--runs-dir "$(runs_dir)",)

# Purpose: Probe static SQL join guards and DuckDB EXPLAIN (FORMAT JSON) plans
# Examples:
#   make sql-probe stage=all
#   make sql-probe stage=35 sample_blocks=5
sql-probe:
	@$(EXEC_PY) tools/sql_probe.py \
		$(if $(sql),--sql "$(sql)",) \
		$(if $(stage),--stage "$(stage)",) \
		$(if $(run),--run "$(run)",) \
		$(if $(sample_blocks),--sample-blocks "$(sample_blocks)",) \
		$(if $(filter 1 true TRUE yes,$(analyze)),--analyze,)

# Purpose: Trace static AST, SQL, Config, SSOT, and Test impact for a file, symbol, or [TAG]
# Examples:
#   make impact target=tools/check_qa.py
#   make impact target=TOOL-DEVEX-01 max_bytes=4096
impact:
	@if [ -z "$(target)" ]; then echo "❌ Usage: make impact target=<path|symbol|TAG> [max_bytes=4096]"; exit 1; fi
	@$(EXEC_PY) tools/impact_graph.py --target "$(target)" $(if $(max_bytes),--max-bytes "$(max_bytes)",)

# Purpose: Probe O(1) Parquet metadata/schema, audit Parquets, and report alerts for a stage
# Examples:
#   make schema-probe stage=prep_origins_res11
#   make schema-probe dag=infra stage=infra_build_isochrones_res9 max_bytes=4096
schema-probe:
	@if [ -z "$(stage)" ]; then echo "❌ Usage: make schema-probe stage=<stage_id> [run=...] [dag=...] [max_bytes=4096]"; exit 1; fi
	@$(EXEC_PY) tools/schema_probe.py --stage "$(stage)" \
		$(if $(run),--run "$(run)",) \
		$(if $(dag),--dag "$(dag)",) \
		$(if $(max_bytes),--max-bytes "$(max_bytes)",)

# Purpose: Audit static dead references across Python AST, INI keys, CSV rows, and SQL temp relations
# Examples:
#   make audit-dead-refs
#   make audit-dead-refs scope=sql fail_on_dead=1 max_bytes=4096
audit-dead-refs:
	@$(EXEC_PY) tools/audit_dead_refs.py \
		$(if $(scope),--scope "$(scope)",) \
		$(if $(filter 1 true TRUE yes,$(fail_on_dead)),--fail-on-dead,) \
		$(if $(max_bytes),--max-bytes "$(max_bytes)",)

# Purpose: Audit O(1) Parquet metadata, QGIS vs scalar WKB double-guard, ZSTD codec, RG size, and Z-Order monotonicity
# Examples:
#   make audit-parquet-meta run=ISO_20261205T060658_2026-11-18.0_brussels_brussels
#   make audit-parquet-meta overture=active dataset=brussels fail_on_error=1
audit-parquet-meta:
	@$(EXEC_PY) tools/audit_parquet_meta.py \
		$(if $(run),--run "$(run)",) \
		$(if $(dag),--dag "$(dag)",) \
		$(if $(overture),--overture "$(overture)",) \
		$(if $(dataset),--dataset "$(dataset)",) \
		$(if $(path),--path "$(path)",) \
		$(if $(filter 1 true TRUE yes,$(fail_on_error)),--fail-on-error,) \
		$(if $(max_bytes),--max-bytes "$(max_bytes)",)

# Purpose: Diff Overture brand catalogs (non-commercial networks) and ISO pyramid/NMS stratum drift
# Examples:
#   make diff-brands-stratum rel_a=2026-10-21.0 rel_b=2026-11-18.0 dataset=brussels
#   make diff-brands-stratum run_a=<ref_run_id> run_b=<new_run_id> fail_on_drift=1
diff-brands-stratum:
	@$(EXEC_PY) tools/diff_brands_stratum.py \
		$(if $(rel_a),--rel-a "$(rel_a)",) \
		$(if $(rel_b),--rel-b "$(rel_b)",) \
		$(if $(dataset),--dataset "$(dataset)",) \
		$(if $(run_a),--run-a "$(run_a)",) \
		$(if $(run_b),--run-b "$(run_b)",) \
		$(if $(threshold),--drift-threshold-pct "$(threshold)",) \
		$(if $(filter 1 true TRUE yes,$(fail_on_drift)),--fail-on-drift,) \
		$(if $(max_bytes),--max-bytes "$(max_bytes)",)

# Purpose: Run workspace audit, mypy static analysis, and pytest suite (optionally filtered by k)
# Examples:
#   make test
#   make test k="TOOL_DEVEX_01"
test:
	@echo "=================================================="
	@echo "🔍 [GLOBAL-ARC-31] AUDITING WORKSPACE INTEGRITY..."
	@$(EXEC_PY) tools/audit_workspace.py
	@echo "🔍 [GLOBAL-ARC-24] RUNNING MYPY STATIC ANALYSIS..."
	@$(EXEC_PY) -m mypy config core executors tests tools main.py
	@echo "🧪 RUNNING PYTEST TEST SUITE..."
	@if [ -n "$(k)" ]; then \
		echo "🎯 Filtering by keyword: $(k)"; \
		$(EXEC_PY) -m pytest -p no:sugar -q --tb=short --no-header tests/ -k "$(k)"; \
	else \
		$(EXEC_PY) -m pytest -p no:sugar -q --tb=short --no-header tests/; \
	fi

# Purpose: Synchronize Time Capsule YAML contracts and Markdown documentation for a target run
# Examples:
#   make doc run=data/runs/iso/ISO_20261127T113525_2026-10-21.0_brussels_brussels
#   make doc run=data/runs/iso/ISO_20261127T113525_2026-10-21.0_brussels_brussels preserve_yaml=1
doc:
	@RUN_DIR="$(if $(run),$(run),$(r))"; \
	if [ -z "$$RUN_DIR" ]; then echo "❌ Usage: make doc run=data/runs/iso/ISO_XXXXXX [preserve_yaml=1] (or r=...)"; exit 1; fi; \
	$(EXEC_PY) tools/generate_docs.py $(if $(v),"$(v)",) --run-dir "$$RUN_DIR" $(if $(filter 1 true TRUE yes,$(preserve_yaml)),--preserve-yaml,)

# Purpose: Export codebase archive or AST symbol directory tree via tools/export_codebase.py
# Examples:
#   make export
#   make export tree=1 all=1
#   make export incl="tools,makefiles" out="tmp/custom_export.txt"
export:
	@$(EXEC_PY) tools/export_codebase.py \
		$(if $(v),"$(v)",) \
		$(if $(filter 1 true TRUE yes,$(yaml)),--include-yaml,) \
		$(if $(filter 1 true TRUE yes,$(all)),--all,) \
		$(if $(incl),--incl "$(incl)",$(if $(inc),--incl "$(inc)",)) \
		$(if $(excl),--excl "$(excl)",) \
		$(if $(filter 1 true TRUE yes,$(tree)),--tree-only,) \
		$(if $(out),--out "$(out)",$(if $(filter 1 true TRUE yes,$(tree)),--out "tmp/repo_tree.txt",))

# Purpose: Export full AST repository symbol tree to tmp/repo_tree.txt
# Examples:
#   make tree
#   make tree incl="docs/ssot/yaml,core/sql"
tree:
	@$(MAKE) --no-print-directory export tree=1 all=$(if $(all),$(all),1)

# Purpose: Stream run validation bundle to tmp/validation_<run_id>.txt in O(1) RAM
# Examples:
#   make export-validate
#   make export-validate run=ISO_20261127T113525_2026-10-21.0_brussels_brussels dag=iso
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

# Purpose: Create a versioned release commit and Git tag via tools/release.sh
# Examples:
#   make release m="feat: standardize makefile help"
#   make release m="chore: tag baseline" v=v1
release:
	@if [ -z "$(m)" ]; then echo "❌ Usage: make release m=\"feat: message\" [v=<tag>]"; exit 1; fi
	@$(EXEC_SH) "chmod +x tools/release.sh && ./tools/release.sh \"$(m)\" \"$(v)\""

# Purpose: Clean Python, mypy, and pytest caches plus non-canonical tmp/ residues
# Examples:
#   make clean
#   make clean && make tree
clean:
	@echo "=================================================="
	@echo "🧹 CLEANING CACHES AND ARTIFACTS..."
	@echo "=================================================="
	rm -rf .mypy_cache .pytest_cache tmp/.check_qa_stamp.json tmp/sessions tmp/agy_logs tmp/.active_session tmp/draft_* tmp/run_lot*.sh tmp/run_night_batch*.sh tmp/setup_lot*.sh tmp/create_lot*.sh tmp/*.md tmp/*.md__
	find . -type d -name "__pycache__" -exec rm -rf {} +
	@echo "✅ Environment cleaned."

# Purpose: Remove dynamic override/*_override.ini files while preserving override/.gitkeep
# Examples:
#   make clean-overrides
#   make clean-overrides && make iso-activate stages="0-100" toi=brussels
clean-overrides:
	@echo "🧹 [GLOBAL-ARC-52] Removing dynamic override/*_override.ini files (preserving override/.gitkeep)..."
	rm -f override/*_override.ini
	@echo "✅ Dynamic overrides purged."

# ==============================================================================
# UNIFIED BATCH SCHEDULER & ANTIGRAVITY CLI (AGY) WORKFLOW ([TOOL-DEVEX-04/07])
# ==============================================================================
# `make batch-plan` is the sole canonical entrypoint (including single-mission
# runs such as `make batch-plan ids="95"`). `tools/agy_run.py` is an internal
# PTY runner invoked exclusively by `run_batch.sh`; all session artifacts
# (isolated `prompt_initio.txt`, logs, `final_report.md`) reside in the batch
# capsule `data/batches/<BATCH_ID>/<seq>__<id>_<slug>/` (only `tmp/repo_tree.txt`
# via `make tree` is produced under `tmp/` during autonomous execution).
# ==============================================================================

# Purpose: Plan, queue, start, or resume an autonomous mission batch via tools/batch_scheduler.py
# Examples:
#   make batch-plan ids="136"
#   make batch-plan ids="136" timeout=43200 idle_timeout=1800
#   make batch-plan ids="136" head=1
#   make batch-plan ids="136" after=127.7
#   make batch-plan ids="134,135,136" runs="ISO_20261127T113525_2026-10-21.0_brussels_brussels"
#   make batch-plan resume=1 lot=94.1
batch-plan:
	@if [ -n "$(filter 1 true TRUE yes,$(if $(filter command line,$(origin resume)),$(resume),))" ]; then \
		python3 tools/batch_scheduler.py resume \
			$(if $(filter command line,$(origin lot)),--id "$(lot)",$(if $(filter command line,$(origin id)),--id "$(id)",)) \
			$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin reinv)),$(reinv),)),--reinv,) \
			$(if $(filter 0,$(if $(filter command line,$(origin bg)),$(bg),)),--fg,--bg) \
			$(if $(filter command line,$(origin inv_model)),--inv-model "$(inv_model)",) \
			$(if $(filter command line,$(origin run_model)),--run-model "$(run_model)",) \
			$(if $(filter command line,$(origin model)),--model "$(model)",) \
			$(if $(filter command line,$(origin effort)),--effort "$(effort)",) \
			$(if $(filter command line,$(origin timeout)),--timeout "$(timeout)",) \
			$(if $(filter command line,$(origin idle_timeout)),--idle-timeout "$(idle_timeout)",); \
	else \
		if [ -z "$(if $(filter command line,$(origin ids)),$(ids),)" ]; then \
			echo "❌ Usage: make batch-plan ids=\"001,002\" [runs=\"run1,run2\"] [lot=<N>] [head=1 | after=<lot>] [bg=0|1] [inv_model=gemini-4-neon-high] [run_model=gemini-4-neon-medium] [model=...] [effort=...] [timeout=<sec>] [idle_timeout=<sec>] | make batch-plan resume=1 [lot=<N|N.M|N,>] [reinv=1] [bg=0|1] [timeout=<sec>] [idle_timeout=<sec>]"; exit 1; \
		fi; \
		python3 tools/batch_scheduler.py plan --ids "$(if $(filter command line,$(origin ids)),$(ids),)" \
			$(if $(filter command line,$(origin runs)),--runs "$(runs)",) \
			$(if $(filter command line,$(origin lot)),--lot "$(lot)",) \
			$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin head)),$(head),)),--head,) \
			$(if $(filter command line,$(origin after)),--after "$(after)",) \
			$(if $(filter 0,$(if $(filter command line,$(origin bg)),$(bg),)),--fg,--bg) \
			$(if $(filter command line,$(origin inv_model)),--inv-model "$(inv_model)",) \
			$(if $(filter command line,$(origin run_model)),--run-model "$(run_model)",) \
			$(if $(filter command line,$(origin model)),--model "$(model)",) \
			$(if $(filter command line,$(origin effort)),--effort "$(effort)",) \
			$(if $(filter command line,$(origin timeout)),--timeout "$(timeout)",) \
			$(if $(filter command line,$(origin idle_timeout)),--idle-timeout "$(idle_timeout)",); \
	fi

# Purpose: Cancel one or more QUEUED batch lots, remove their directories, and print their replay commands
# Examples:
#   make batch-cancel lot=94.1
#   make batch-cancel lot=94.1,
batch-cancel:
	@TARGET="$(if $(filter command line,$(origin lot)),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -z "$$TARGET" ]; then \
		echo "❌ Usage: make batch-cancel lot=<batch_id|lotN[.M]|N[.M]|N[.M],> (or id=...)"; exit 1; \
	fi; \
	python3 tools/batch_scheduler.py cancel --id "$$TARGET"

# Purpose: Stop the active batch worker or targeted lot family (cascade lot<N>.*) and reconcile batch_state.parquet to ABORTED
# Examples:
#   make batch-stop
#   make batch-stop lot=106
#   make batch-stop lot=106.0
batch-stop:
	@TARGET="$(if $(filter command line,$(origin lot)),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -n "$$TARGET" ]; then \
		python3 tools/batch_scheduler.py stop --lot "$$TARGET"; \
	else \
		python3 tools/batch_scheduler.py stop; \
	fi

# Purpose: Update queue status of one or more non-active batch lots in batch_queue.parquet
# Examples:
#   make batch-update lot="94.1" status=DONE
#   make batch-update lot="94.1-94.3" status=ARCHIVED
batch-update:
	@TARGET="$(if $(filter command line,$(origin lot)),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -z "$$TARGET" ] || [ -z "$(if $(filter command line,$(origin status)),$(status),)" ]; then \
		echo "❌ Usage: make batch-update lot=\"<batch_id|lotN[.M]|N[.M]|94.1-94.3|N[.M],>\" status=<DONE|FAILED|CANCELLED|QUEUED|ABORTED|PENDING|ARCHIVED>"; exit 1; \
	fi; \
	python3 tools/batch_scheduler.py update --lot "$$TARGET" --status "$(if $(filter command line,$(origin status)),$(status),)"

# Purpose: Atomically delete one or more non-active batch lots and print their replay command
# Examples:
#   make batch-delete lot="94.1"
#   make batch-delete lot=94.1,
batch-delete:
	@TARGET="$(if $(filter command line,$(origin lot)),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -z "$$TARGET" ]; then \
		echo "❌ Usage: make batch-delete lot=\"<batch_id|lotN[.M]|N[.M]|94.1-94.3|N[.M],>\""; exit 1; \
	fi; \
	python3 tools/batch_scheduler.py delete --lot "$$TARGET"

# Purpose: Archive non-RUNNING batch lots to data/batches/_archive/ without touching docs/missions/
# Examples:
#   make batch-archive lot="94.1-94.3" dry_run=1
#   make batch-archive lot=94, dry_run=1
batch-archive:
	@TARGET="$(if $(filter command line,$(origin lot)),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -z "$$TARGET" ]; then \
		echo "❌ Usage: make batch-archive lot=\"<X[.m]-Y[.n]|94.1,94.2|N[.M],>\" [dry_run=1] (or id=...)"; exit 1; \
	fi; \
	python3 tools/batch_scheduler.py archive --lot "$$TARGET" $(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin dry_run)),$(dry_run),)),--dry-run,)

# Purpose: Display recent batch lots or filtered multi-lot status/details ordered by execution RANK including DURATION_M
# Examples:
#   make batch-status
#   make batch-status lot=94.1
#   make batch-status lot=94,
batch-status:
	@TARGET="$(if $(filter command line,$(origin lot)),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -n "$$TARGET" ]; then \
		python3 tools/batch_scheduler.py status --lot "$$TARGET"; \
	else \
		python3 tools/batch_scheduler.py status; \
	fi

# Purpose: Export batch status, step details, and final reports including DURATION_M
# Examples:
#   make batch-export-reports
#   make batch-export-reports lot=94.1-94.3
batch-export-reports:
	@python3 tools/batch_scheduler.py export-reports \
		$(if $(filter command line,$(origin lot)),--lot "$(lot)",$(if $(filter command line,$(origin id)),--lot "$(id)",)) \
		$(if $(filter command line,$(origin out)),--output "$(out)",)

# Purpose: Follow live batch_master.log output for the active or targeted batch lot
# Examples:
#   make batch-tail
#   make batch-tail lot=94.1
batch-tail:
	@$(MAKE) --no-print-directory batch-status $(if $(filter command line,$(origin lot)),lot="$(lot)",$(if $(filter command line,$(origin id)),id="$(id)",))
	@LATEST=$$(python3 tools/batch_scheduler.py resolve-log $(if $(filter command line,$(origin lot)),--id "$(lot)",$(if $(filter command line,$(origin id)),--id "$(id)",))) && \
	echo "📡 Tailing batch_master.log: $$LATEST (Ctrl+C detaches tail without stopping batch)" && \
	tail -f "$$LATEST"

# Purpose: Scaffold or assemble a READ_ONLY diagnostic mission file via tools/om_manager.py
# Examples:
#   make om-read slug=audit_s52_ram
#   make om-read slug=audit_s52_ram body=tmp/body.md from_lot=176.1 dryrun=1
om-read:
	@SLUG="$(if $(filter command line,$(origin slug)),$(slug),)"; \
	if [ -z "$$SLUG" ]; then echo "❌ Usage: make om-read slug=<snake_case> [body=<path>] [from_lot=<176.1,177.0>] [title=\"...\"] [dryrun=1]"; exit 1; fi; \
	python3 tools/om_manager.py read --slug "$$SLUG" \
		$(if $(filter command line,$(origin body)),--body "$(body)",) \
		$(if $(filter command line,$(origin from_lot)),--from-lot "$(from_lot)",) \
		$(if $(filter command line,$(origin title)),--title "$(title)",) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin dryrun)),$(dryrun),)),--dryrun,)

# Purpose: Scaffold or assemble a READ_ONLY_PLAN mission file via tools/om_manager.py
# Examples:
#   make om-plan slug=plan_devex_cli
#   make om-plan slug=plan_devex_cli body=tmp/body.md from_lot=176.1,177.0 dryrun=1
om-plan:
	@SLUG="$(if $(filter command line,$(origin slug)),$(slug),)"; \
	if [ -z "$$SLUG" ]; then echo "❌ Usage: make om-plan slug=<snake_case> [body=<path>] [from_lot=<176.1,177.0>] [title=\"...\"] [dryrun=1]"; exit 1; fi; \
	python3 tools/om_manager.py plan --slug "$$SLUG" \
		$(if $(filter command line,$(origin body)),--body "$(body)",) \
		$(if $(filter command line,$(origin from_lot)),--from-lot "$(from_lot)",) \
		$(if $(filter command line,$(origin title)),--title "$(title)",) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin dryrun)),$(dryrun),)),--dryrun,)

# Purpose: Scaffold or assemble a WRITE_COMMIT mission file via tools/om_manager.py
# Examples:
#   make om-write slug=fix_s52_spill
#   make om-write slug=fix_s52_spill body=tmp/body.md from_lot=178.0 title="Fix S52 Spill" dryrun=1
om-write:
	@SLUG="$(if $(filter command line,$(origin slug)),$(slug),)"; \
	if [ -z "$$SLUG" ]; then echo "❌ Usage: make om-write slug=<snake_case> [body=<path>] [from_lot=<176.1,177.0>] [title=\"...\"] [dryrun=1]"; exit 1; fi; \
	python3 tools/om_manager.py write --slug "$$SLUG" \
		$(if $(filter command line,$(origin body)),--body "$(body)",) \
		$(if $(filter command line,$(origin from_lot)),--from-lot "$(from_lot)",) \
		$(if $(filter command line,$(origin title)),--title "$(title)",) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin dryrun)),$(dryrun),)),--dryrun,)

# Purpose: Lint a mission file (latest by default, or targeted by id or file) via tools/om_manager.py
# Examples:
#   make om-lint
#   make om-lint id=001
#   make om-lint file=docs/missions/001_fix_hygiene_dette_technique_et_fractales.md
om-lint:
	@python3 tools/om_manager.py lint \
		$(if $(filter command line,$(origin id)),--id "$(id)",) \
		$(if $(filter command line,$(origin file)),--file "$(file)",)
