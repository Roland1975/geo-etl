# makefiles/00_helpers.mk

.PHONY: help status check-q check-fast audit-workspace audit-fractal budget test capsule-inspect capsule-audit capsule-widget cockpit reproduce-script runs-migrate metrics-summary metrics-forecast metrics-chart metrics-matrix sql-probe impact schema-probe audit-dead-refs audit-parquet-meta diff-brands-stratum doc export tree export-validate release clean clean-overrides datalake-clean pin unpin pins om-read om-plan om-write om-lint ssot-publish common-export

# Purpose: Display grouped Makefile command reference (use examples=1 for full usage examples)
# Examples:
#   make help
#   make help examples=1
help:
	@python3 tools/make_help.py $(if $(filter 1 true TRUE yes,$(examples)),--examples,)

# Purpose: Display read-only multi-table ASCII live status for active batch, 4-DAG ETL capsules, and self-heal/auto-resume
# Examples:
#   make status
#   make status lot=286.2
#   make status run=ISO_20261220T110152_2026-11-18.0_benelux_border_corridor_arlon_luxembourg
#   make status compact=1
#   make status json=1
status:
	@python3 tools/live_status.py \
		$(if $(filter command line,$(origin lot)),--lot "$(lot)",) \
		$(if $(filter command line,$(origin run)),--run "$(run)",) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin compact)),$(compact),)),--compact,) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin json)),$(json),)),--json,)

# Purpose: Run full 4/4 QA Tollgate with automatic Git-tree stamp cache (force=1 bypasses stamp)
# Examples:
#   make check-q
#   make check-q force=1
check-q:
	@$(EXEC_PY) tools/check_qa.py $(if $(filter 1 true TRUE yes,$(force)),,--use-stamp)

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
#   make capsule-inspect run=ISO_20261127T113525_2026-10-21.0_brussels_brussels stage=37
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

# Purpose: Build offline multi-page Datalake Cockpit HTML portal (OVERTURE v3, INFRA v3, ISO runs & 9-key coherence)
# Examples:
#   make cockpit
#   make cockpit out=tmp/cockpit_preview no_archive=1
#   make cockpit run=ISO_20261207T220251_2026-11-18.0_benelux_border_corridor_brussels json=1
cockpit:
	@$(EXEC_PY) tools/datalake_cockpit.py \
		$(if $(out),--out "$(out)",$(if $(run),,--out "data/cockpit")) \
		$(if $(run),--snapshot-run "$(run)",) \
		$(if $(filter 1 true TRUE yes,$(no_archive)),--no-archive,) \
		$(if $(filter 1 true TRUE yes,$(json)),--json-summary,)

# Purpose: Generate executable E2E Bash reproduction script (Forward greenfield or Reverse capsule lineage)
# Examples:
#   make reproduce-script run=ISO_20261208T181746_2026-11-18.0_benelux_border_corridor_brussels out=tmp/reproduce_e2e.sh
#   make reproduce-script toi=brussels release=auto drop=auto fetch_overture=1 out=tmp/reproduce_brussels.sh
#   make reproduce-script dag=infra json=1
reproduce-script:
	@$(EXEC_PY) tools/reproduce_script.py \
		$(if $(run),--run "$(run)",) \
		$(if $(dag),--dag "$(dag)",) \
		$(if $(toi),--toi "$(toi)",) \
		$(if $(dataset),--dataset "$(dataset)",) \
		$(if $(profile),--profile "$(profile)",) \
		$(if $(release),--release "$(release)",) \
		$(if $(drop),--drop "$(drop)",) \
		$(if $(fetch_overture),--fetch-overture "$(fetch_overture)",) \
		$(if $(fetch_osm),--fetch-osm "$(fetch_osm)",) \
		$(if $(fetch_gtfs),--fetch-gtfs "$(fetch_gtfs)",) \
		$(if $(out),--out "$(out)",) \
		$(if $(filter 1 true TRUE yes,$(json)),--json,)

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
#   make metrics-forecast toi=benelux_fr_de cache_mode=warm
#   make metrics-forecast toi=brussels
#   make metrics-forecast tiles=1524 scenario=overture_only
metrics-forecast:
	@$(EXEC_PY) tools/metrics_forecast.py --forecast \
		$(if $(filter 1 true TRUE yes,$(backfill)),--backfill,) \
		$(if $(profile),--profile "$(profile)",) \
		$(if $(toi),--toi "$(toi)",) \
		$(if $(tiles),--tiles "$(tiles)",) \
		$(if $(scenario),--scenario "$(scenario)",) \
		$(if $(cache_mode),--cache-mode "$(cache_mode)",) \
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
#   make sql-probe stage=37 sample_blocks=5
sql-probe:
	@$(EXEC_PY) tools/sql_probe.py \
		$(if $(sql),--sql "$(sql)",) \
		$(if $(stage),--stage "$(stage)",) \
		$(if $(run),--run "$(run)",) \
		$(if $(sample_blocks),--sample-blocks "$(sample_blocks)",) \
		$(if $(filter 1 true TRUE yes,$(analyze)),--analyze,)

# Purpose: Trace static AST, Makefile, SQL, Config, SSOT, and Test impact for one or more comma-separated targets
# Examples:
#   make impact target=tools/check_qa.py
#   make impact target=REG_EXP_03.yaml
#   make impact target=mixin_datarade_business_sql.py
#   make impact target=BUSINESS_SQL_DOC_FILENAME
#   make impact target=ImpactGraphTool,AuditDeadRefsTool
#   make impact target=makefiles/00_helpers.mk
#   make impact target=audit-dead-refs
#   make impact target=TOOL-DEVEX-01 max_bytes=4096
impact:
	@if [ -z "$(target)" ]; then echo "❌ Usage: make impact target=<path|basename|symbol|CONSTANT|section.key|mk_target|TAG>[,...] [max_bytes=4096]"; exit 1; fi
	@$(EXEC_PY) tools/impact_graph.py --target "$(target)" $(if $(max_bytes),--max-bytes "$(max_bytes)",)

# Purpose: Probe O(1) Parquet metadata/schema, audit Parquets, and report alerts for a stage
# Examples:
#   make schema-probe stage=build_daas_index_res12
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
#   make audit-dead-refs exclude_tests_only=1 fail_on_dead=1
#   make audit-dead-refs scope=sql fail_on_dead=1 max_bytes=4096
audit-dead-refs:
	@$(EXEC_PY) tools/audit_dead_refs.py \
		$(if $(scope),--scope "$(scope)",) \
		$(if $(filter 1 true TRUE yes,$(exclude_tests_only)),--exclude-tests-only,) \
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
	@if [ -z "$(rel_a)$(rel_b)$(run_a)$(run_b)" ]; then echo "❌ Usage: make diff-brands-stratum [rel_a=<rA> rel_b=<rB> [dataset=brussels]] [run_a=<idA> run_b=<idB>] [threshold=2.0] [fail_on_drift=1]"; exit 1; fi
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
	rm -rf __pycache__ .mypy_cache .pytest_cache tmp/.check_qa_stamp.json tmp/sessions tmp/agy_logs tmp/draft_* tmp/run_lot*.sh tmp/run_night_batch*.sh tmp/setup_lot*.sh tmp/create_lot*.sh tmp/*.md tmp/*.md__
	find config core executors tests tools -type d -name "__pycache__" -exec rm -rf {} +
	@echo "✅ Environment cleaned."

# Purpose: Remove dynamic override/*_override.ini files while preserving override/.gitkeep
# Examples:
#   make clean-overrides
#   make clean-overrides && make iso-activate stages="0-100" toi=brussels
clean-overrides:
	@echo "🧹 [GLOBAL-ARC-52] Removing dynamic override/*_override.ini files (preserving override/.gitkeep)..."
	rm -f override/*_override.ini
	@echo "✅ Dynamic overrides purged."

# Purpose: Safely preview or purge obsolete Data Lake artifacts, beta pins, orphan profile caches, archives and stale metrics under V3 whitelist (supports keep_betas=)
# Examples:
#   make datalake-clean
#   make datalake-clean apply=1 include_archives=1 purge_old_drops=1 strict_active=1 prune_metrics=1 keep_betas="v1.04_beta001" keep_runs="ISO_20261209T215043_2026-11-18.0_benelux_border_corridor_benelux_fr_de"
datalake-clean:
	@$(EXEC_PY) tools/clean_datalake.py \
		$(if $(filter 1 true TRUE yes,$(apply)),--apply,--dry-run) \
		$(if $(filter 1 true TRUE yes,$(include_archives)),--include-archives,) \
		$(if $(filter 1 true TRUE yes,$(purge_old_drops)),--purge-old-drops,) \
		$(if $(filter 1 true TRUE yes,$(strict_active)),--strict-active-only,) \
		$(if $(filter 1 true TRUE yes,$(prune_metrics)),--prune-metrics,) \
		$(if $(keep_runs),--keep-runs "$(keep_runs)",) \
		$(if $(keep_infra_revs),--keep-infra-revs "$(keep_infra_revs)",) \
		$(if $(keep_betas),--keep-betas "$(keep_betas)",) \
		$(if $(data_dir),--data-dir "$(data_dir)",) \
		$(if $(filter 1 true TRUE yes,$(json)),--json,)

# Purpose: Scaffold or assemble a READ_ONLY diagnostic mission file via orchestrator/tools/om_manager.py
# Examples:
#   make om-read slug=audit_s52_ram
#   make om-read slug=audit_s52_ram body=tmp/body.md from_lot=176.1 dryrun=1
#   make om-read slug=audit_builder target=isfyou-builder
om-read:
	@SLUG="$(if $(filter command line,$(origin slug)),$(slug),)"; \
	if [ -z "$$SLUG" ]; then echo "❌ Usage: make om-read slug=<snake_case> [target=<name>] [body=<path>] [from_lot=<176.1,177.0>] [title=\"...\"] [dryrun=1]"; exit 1; fi; \
	PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/om_manager.py read --slug "$$SLUG" \
		$(if $(filter command line,$(origin target)),--target "$(target)",) \
		$(if $(filter command line,$(origin body)),--body "$(body)",) \
		$(if $(filter command line,$(origin from_lot)),--from-lot "$(from_lot)",) \
		$(if $(filter command line,$(origin title)),--title "$(title)",) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin dryrun)),$(dryrun),)),--dryrun,)

# Purpose: Scaffold or assemble a READ_ONLY_PLAN mission file via orchestrator/tools/om_manager.py
# Examples:
#   make om-plan slug=plan_devex_cli
#   make om-plan slug=plan_devex_cli body=tmp/body.md from_lot=176.1,177.0 dryrun=1
#   make om-plan slug=plan_builder target=isfyou-builder
om-plan:
	@SLUG="$(if $(filter command line,$(origin slug)),$(slug),)"; \
	if [ -z "$$SLUG" ]; then echo "❌ Usage: make om-plan slug=<snake_case> [target=<name>] [body=<path>] [from_lot=<176.1,177.0>] [title=\"...\"] [dryrun=1]"; exit 1; fi; \
	PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/om_manager.py plan --slug "$$SLUG" \
		$(if $(filter command line,$(origin target)),--target "$(target)",) \
		$(if $(filter command line,$(origin body)),--body "$(body)",) \
		$(if $(filter command line,$(origin from_lot)),--from-lot "$(from_lot)",) \
		$(if $(filter command line,$(origin title)),--title "$(title)",) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin dryrun)),$(dryrun),)),--dryrun,)

# Purpose: Scaffold or assemble a WRITE_COMMIT mission file via orchestrator/tools/om_manager.py
# Examples:
#   make om-write slug=fix_s52_spill
#   make om-write slug=fix_s52_spill body=tmp/body.md from_lot=178.0 title="Fix S52 Spill" dryrun=1
#   make om-write slug=fix_builder target=isfyou-builder
om-write:
	@SLUG="$(if $(filter command line,$(origin slug)),$(slug),)"; \
	if [ -z "$$SLUG" ]; then echo "❌ Usage: make om-write slug=<snake_case> [target=<name>] [body=<path>] [from_lot=<176.1,177.0>] [title=\"...\"] [dryrun=1]"; exit 1; fi; \
	PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/om_manager.py write --slug "$$SLUG" \
		$(if $(filter command line,$(origin target)),--target "$(target)",) \
		$(if $(filter command line,$(origin body)),--body "$(body)",) \
		$(if $(filter command line,$(origin from_lot)),--from-lot "$(from_lot)",) \
		$(if $(filter command line,$(origin title)),--title "$(title)",) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin dryrun)),$(dryrun),)),--dryrun,)

# Purpose: Lint a mission file (latest by default, or targeted by id, lot, file, or target) via orchestrator/tools/om_manager.py
# Examples:
#   make om-lint
#   make om-lint id=001
#   make om-lint lot=001
#   make om-lint target=isfyou-builder id=050
#   make om-lint file=docs/missions/001_plan_high_synchronisation_missions_generiques.md
om-lint:
	@PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/om_manager.py lint \
		$(if $(filter command line,$(origin target)),--target "$(target)",) \
		$(if $(filter command line,$(origin id)),--id "$(id)",) \
		$(if $(filter command line,$(origin lot)),--lot "$(lot)",) \
		$(if $(filter command line,$(origin file)),--file "$(file)",)

# Purpose: Pin a versioned Git-like release/patch/beta under data/pins/<release>/ or a sentinel under data/pins/sentinels/
# Examples:
#   make pin release=v1.03 parent=v1.02 overture=OVERTURE_20261223T010500_2026-11-18.0_benelux_border_corridor infra=REV_20261223T084500 iso=ISO_20261223T084600 exports=EXP_20261223T091900 verdict=data/batches/audit/final_report.md
#   make pin release=v1.03.01 parent=v1.03 origin=exports reason="svg basemap patch" exports=EXP_20261223T170000 verdict=data/batches/audit/final_report.md
#   make pin release=v1.04_beta001 parent=v1.03 iso=ISO_20261225T100000
#   make pin sentinel=sentinel_uccle_commune target=ISO_20261222T120000_2026-11-18.0_benelux_border_corridor_uccle_commune
pin:
	@if [ -z "$(release)" ] && [ -z "$(sentinel)" ]; then echo "Usage: make pin release=<vX.XX|vX.XX.YY|vX.XX[.YY]_betaNNN> [parent=...] [mode=release|beta] [promotion_mode=E2E_FULL|QUASI_E2E_COLD|PATCH_EXPORTS|PATCH_ISO|PATCH_INFRA|PATCH_OVERTURE] [origin=exports|iso|infra|overture] [reason=...] [overture_raw=...] [overture=...] [infra=...] [iso=...] [exports=...] [verdict=...] [force=1] OR make pin sentinel=<name> target=<ISO_*> [force=1]"; exit 1; fi
	@$(EXEC_PY) tools/manage_pins.py pin \
		$(if $(release),--release "$(release)",) \
		$(if $(parent),--parent "$(parent)",) \
		$(if $(mode),--mode "$(mode)",) \
		$(if $(promotion_mode),--promotion-mode "$(promotion_mode)",) \
		$(if $(origin),--origin "$(origin)",) \
		$(if $(reason),--reason "$(reason)",) \
		$(if $(overture_raw),--overture-raw "$(overture_raw)",) \
		$(if $(overture),--overture "$(overture)",) \
		$(if $(infra),--infra "$(infra)",) \
		$(if $(iso),--iso "$(iso)",) \
		$(if $(exports),--exports "$(exports)",) \
		$(if $(verdict),--verdict "$(verdict)",) \
		$(if $(lot_id),--lot-id "$(lot_id)",) \
		$(if $(batch_id),--batch-id "$(batch_id)",) \
		$(if $(sentinel),--sentinel "$(sentinel)",) \
		$(if $(target),--target "$(target)",) \
		$(if $(filter 1 true TRUE yes,$(force)),--force,) \
		$(if $(build_id),--build-id "$(build_id)",) \
		$(if $(git_commit),--git-commit "$(git_commit)",) \
		$(if $(data_dir),--data-dir "$(data_dir)",) \
		$(if $(filter 1 true TRUE yes,$(json)),--json,)

# Purpose: Remove a versioned release/patch/beta directory or sentinel symlink from data/pins/
# Examples:
#   make unpin release=v1.04_beta001
#   make unpin release=v1.03.01
#   make unpin sentinel=sentinel_uccle_commune json=1
unpin:
	@if [ -z "$(release)" ] && [ -z "$(sentinel)" ]; then echo "Usage: make unpin release=<vX.XX|vX.XX.YY|vX.XX[.YY]_betaNNN> [data_dir=...] [json=1] OR make unpin sentinel=<name> [data_dir=...] [json=1]"; exit 1; fi
	@$(EXEC_PY) tools/manage_pins.py unpin \
		$(if $(release),--release "$(release)",) \
		$(if $(sentinel),--sentinel "$(sentinel)",) \
		$(if $(data_dir),--data-dir "$(data_dir)",) \
		$(if $(filter 1 true TRUE yes,$(json)),--json,)

# Purpose: List versioned release, beta, and sentinel pins under data/pins/ (compact <=4096 B; full=1 for Target & Lineage Chain)
# Examples:
#   make pins
#   make pins release=v1.03 full=1
#   make pins dag=iso beta=0 json=1
pins:
	@$(EXEC_PY) tools/manage_pins.py list \
		$(if $(release),--release "$(release)",) \
		$(if $(dag),--dag "$(dag)",) \
		$(if $(filter 0 false FALSE no,$(beta)),--no-betas,) \
		$(if $(filter 1 true TRUE yes,$(beta)),--include-betas,) \
		$(if $(filter 1 true TRUE yes,$(full)),--full,) \
		$(if $(data_dir),--data-dir "$(data_dir)",) \
		$(if $(filter 1 true TRUE yes,$(json)),--json,)

# Purpose: Publish, list (default 10 latest; all=1 or limit=N), verify, or pin immutable versioned SSOT snapshots under data/ssot/{build_id}/
# Examples:
#   make ssot-publish
#   make ssot-publish scope=portable dry_run=1
#   make ssot-publish list=1
#   make ssot-publish list=1 all=1
#   make ssot-publish verify=b661-lot292.1 write_pin=.ssot-pin.json
ssot-publish:
	@python3 tools/publish_ssot.py \
		$(if $(filter command line,$(origin build_id)),--build-id "$(build_id)",) \
		$(if $(filter command line,$(origin scope)),--scope "$(scope)",) \
		$(if $(filter command line,$(origin output_dir)),--output-dir "$(output_dir)",) \
		$(if $(filter command line,$(origin root_dir)),--root-dir "$(root_dir)",) \
		$(if $(filter command line,$(origin verify)),--verify "$(verify)",) \
		$(if $(filter command line,$(origin expected_sha256)),--expected-sha256 "$(expected_sha256)",) \
		$(if $(filter command line,$(origin pin_file)),--pin-file "$(pin_file)",) \
		$(if $(filter command line,$(origin write_pin)),--write-pin "$(write_pin)",) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin list)),$(list),)),--list,) \
		$(if $(filter command line,$(origin limit)),--limit "$(limit)",) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin all)),$(all),)),--all,) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin dry_run)),$(dry_run),)),--dry-run,) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin json)),$(json),)),--json,)

# Purpose: Export immutable Option A common release bundle under data/common/{release}_{build_id}/ and seal release.json
# Examples:
#   make common-export release=v1.03 dry_run=1
#   make common-export release=v1.03 build_id=b739-lot319.2 json=1
common-export:
	@if [ -z "$(if $(filter command line,$(origin release)),$(release),)" ]; then echo "Usage: make common-export release=<vX.XX> [build_id=<bN-lotX.Y>] [data_dir=...] [dry_run=1] [json=1]"; exit 1; fi
	@python3 tools/export_common_release.py \
		$(if $(filter command line,$(origin release)),--release "$(release)",) \
		$(if $(filter command line,$(origin build_id)),--build-id "$(build_id)",) \
		$(if $(filter command line,$(origin data_dir)),--data-dir "$(data_dir)",) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin dry_run)),$(dry_run),)),--dry-run,) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin json)),$(json),)),--json,)
