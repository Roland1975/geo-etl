# makefiles/01_pipeline_devex.mk

DEFAULT_AGY_INV_MODEL ?= gemini-4-neon-high
DEFAULT_AGY_RUN_MODEL ?= gemini-4-neon-medium

.PHONY: etl activate infra infra-activate view batch-plan batch-cancel batch-stop batch-update batch-delete batch-status batch-export-reports batch-tail

etl:
	@echo "=================================================="
	@echo "🚀 RUNNING GEO ETL PIPELINE..."
	@echo "=================================================="
	@$(EXEC_PY) main.py $(if $(dag),--dag "$(dag)",)

activate:
	@if [ -z "$(aliases)" ]; then echo "❌ Usage : make activate aliases=\"0-52\" [dag=iso] [release=...] [dataset=...] [toi=...] [profile=...]"; exit 1; fi
	@CMD="python tools/toggle_aliases.py --aliases \"$(aliases)\""; \
	if [ -n "$(dag)" ]; then CMD="$$CMD --dag \"$(dag)\""; fi; \
	if [ -n "$(release)" ]; then CMD="$$CMD --release \"$(release)\""; fi; \
	if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
	if [ -n "$(dataset)" ]; then CMD="$$CMD --dataset \"$(dataset)\""; fi; \
	if [ -n "$(profile)" ]; then CMD="$$CMD --gtfs-profile \"$(profile)\""; fi; \
	$(EXEC_SH) "$$CMD"

infra:
	@echo "=================================================="
	@echo "🏗️  RUNNING GEO ETL INFRA DAG..."
	@echo "=================================================="
	@$(EXEC_PY) main.py --dag infra

infra-activate:
	@if [ -z "$(aliases)" ]; then echo "❌ Usage : make infra-activate aliases=\"0-40\" [toi=...] [profile=...] [osm_release=...] [gtfs_release=...]"; exit 1; fi
	@CMD="python tools/toggle_aliases.py --dag infra --aliases \"$(aliases)\""; \
	if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
	if [ -n "$(profile)" ]; then CMD="$$CMD --gtfs-profile \"$(profile)\""; fi; \
	if [ -n "$(osm_release)" ]; then CMD="$$CMD --osm-release \"$(osm_release)\""; fi; \
	if [ -n "$(gtfs_release)" ]; then CMD="$$CMD --gtfs-release \"$(gtfs_release)\""; fi; \
	$(EXEC_SH) "$$CMD"

view:
	@if [ -n "$(h3)" ]; then \
		$(EXEC_SH) "python tools/qa_viewer.py --h3 \"$(h3)\""; \
	elif [ -n "$(geojson)" ]; then \
		$(EXEC_SH) "python tools/qa_viewer.py --geojson '$(subst ",\",$(geojson))'"; \
	else \
		echo "❌ Usage: make view h3=\"XXX\" or make view geojson='{...}'"; exit 1; \
	fi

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
batch-plan:
	@if [ -n "$(filter 1 true TRUE yes,$(resume))" ]; then \
		python3 tools/batch_scheduler.py resume \
			$(if $(filter command line,$(origin id)),--id "$(id)",) \
			$(if $(filter 1 true TRUE yes,$(reinv)),--reinv,) \
			$(if $(filter 0,$(bg)),--fg,--bg) \
			$(if $(inv_model),--inv-model "$(inv_model)",) \
			$(if $(run_model),--run-model "$(run_model)",) \
			$(if $(model),--model "$(model)",) \
			$(if $(effort),--effort "$(effort)",); \
	else \
		if [ -z "$(ids)" ]; then \
			echo "❌ Usage: make batch-plan ids=\"01,02\" [runs=\"run1,run2\"] [lot=<N>] [bg=0|1] [inv_model=gemini-4-neon-high] [run_model=gemini-4-neon-medium] [model=...] [effort=...] | make batch-plan resume=1 [id=...] [reinv=1] [bg=0|1]"; exit 1; \
		fi; \
		python3 tools/batch_scheduler.py plan --ids "$(ids)" \
			$(if $(runs),--runs "$(runs)",) \
			$(if $(lot),--lot "$(lot)",) \
			$(if $(filter 0,$(bg)),--fg,--bg) \
			$(if $(inv_model),--inv-model "$(inv_model)",) \
			$(if $(run_model),--run-model "$(run_model)",) \
			$(if $(model),--model "$(model)",) \
			$(if $(effort),--effort "$(effort)",); \
	fi

batch-cancel:
	@if [ -z "$(id)" ]; then \
		echo "❌ Usage: make batch-cancel id=<batch_id|lotN|N>"; exit 1; \
	fi
	@python3 tools/batch_scheduler.py cancel --id "$(id)"

batch-stop:
	@python3 tools/batch_scheduler.py stop

batch-update:
	@TARGET="$(if $(lot),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -z "$$TARGET" ] || [ -z "$(status)" ]; then \
		echo "❌ Usage: make batch-update lot=<batch_id|lotN|N> status=<DONE|FAILED|CANCELLED|QUEUED|ABORTED|PENDING>"; exit 1; \
	fi; \
	python3 tools/batch_scheduler.py update --lot "$$TARGET" --status "$(status)"

batch-delete:
	@TARGET="$(if $(lot),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -z "$$TARGET" ]; then \
		echo "❌ Usage: make batch-delete lot=<batch_id|lotN|N>"; exit 1; \
	fi; \
	python3 tools/batch_scheduler.py delete --lot "$$TARGET"

ifeq (batch-status,$(firstword $(MAKECMDGOALS)))
BATCH_STATUS_EXTRA := $(wordlist 2,$(words $(MAKECMDGOALS)),$(MAKECMDGOALS))
ifneq ($(strip $(BATCH_STATUS_EXTRA)),)
$(eval $(BATCH_STATUS_EXTRA):;@:)
endif
endif

batch-status:
	@python3 tools/batch_scheduler.py status \
		$(if $(n),--last "$(n)",) \
		$(if $(filter command line,$(origin id)),--id "$(id)",) \
		$(BATCH_STATUS_EXTRA)

ifeq (batch-export-reports,$(firstword $(MAKECMDGOALS)))
BATCH_EXPORT_REPORTS_EXTRA := $(wordlist 2,$(words $(MAKECMDGOALS)),$(MAKECMDGOALS))
ifneq ($(strip $(BATCH_EXPORT_REPORTS_EXTRA)),)
$(eval $(BATCH_EXPORT_REPORTS_EXTRA):;@:)
endif
endif

batch-export-reports:
	@python3 tools/batch_scheduler.py export-reports \
		$(if $(n),--last "$(n)",) \
		$(if $(out),--output "$(out)",) \
		$(BATCH_EXPORT_REPORTS_EXTRA)

batch-tail:
	@$(MAKE) --no-print-directory batch-status $(if $(filter command line,$(origin id)),id="$(id)",)
	@LATEST=$$(python3 tools/batch_scheduler.py resolve-log $(if $(filter command line,$(origin id)),--id "$(id)",)) && \
	echo "📡 Tailing batch_master.log: $$LATEST (Ctrl+C detaches tail without stopping batch)" && \
	tail -f "$$LATEST"
