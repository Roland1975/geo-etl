# makefiles/01_pipeline_devex.mk

DEFAULT_AGY_INV_MODEL ?= gemini-4-neon-high
DEFAULT_AGY_RUN_MODEL ?= gemini-4-neon-medium
ifdef GEO_ETL_BATCH_ROOT
export GEO_ETL_BATCH_ROOT
endif
ifdef GEO_ETL_IGNORE_LIVE_WORKER
export GEO_ETL_IGNORE_LIVE_WORKER
endif

.PHONY: etl etl-activate toi-select infra infra-activate overture overture-activate view batch-plan batch-cancel batch-stop batch-update batch-delete batch-archive batch-status batch-export-reports batch-tail

etl:
	@echo "=================================================="
	@echo "🚀 RUNNING GEO ETL PIPELINE..."
	@echo "=================================================="
	@$(EXEC_PY) main.py $(if $(dag),--dag "$(dag)",)

etl-activate:
	@STAGES="$(if $(stages),$(stages),$(aliases))"; \
	if [ -z "$$STAGES" ]; then echo "❌ Usage : make etl-activate stages=\"0-52\" [dag=iso] [release=...] [dataset=...] [toi=...] [profile=...]"; exit 1; fi; \
	CMD="python tools/toggle_aliases.py --stages \"$$STAGES\""; \
	if [ -n "$(dag)" ]; then CMD="$$CMD --dag \"$(dag)\""; fi; \
	if [ -n "$(release)" ]; then CMD="$$CMD --release \"$(release)\""; fi; \
	if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
	if [ -n "$(dataset)" ]; then CMD="$$CMD --dataset \"$(dataset)\""; fi; \
	if [ -n "$(profile)" ]; then CMD="$$CMD --gtfs-profile \"$(profile)\""; fi; \
	$(EXEC_SH) "$$CMD"

activate: etl-activate

toi-select:
	@if [ -z "$(toi)" ]; then echo "❌ Usage : make toi-select toi=<slug> [countries=BE,LU] [dataset=...] [apply=1]"; exit 1; fi
	@$(EXEC_PY) tools/toi_country_selector.py --toi "$(toi)" \
		$(if $(countries),--countries "$(countries)",) \
		$(if $(dataset),--dataset "$(dataset)",) \
		$(if $(filter 1 true TRUE yes,$(apply)),--apply,)

infra:
	@echo "=================================================="
	@echo "🏗️  RUNNING GEO ETL INFRA DAG..."
	@echo "=================================================="
	@$(EXEC_PY) main.py --dag infra

infra-activate:
	@STAGES="$(if $(stages),$(stages),$(aliases))"; \
	if [ -z "$$STAGES" ]; then echo "❌ Usage : make infra-activate stages=\"0-40\" [drop=YYYY-MM-DD] [toi=...] [profile=...] [osm_release=...] [gtfs_release=...]"; exit 1; fi; \
	CMD="python tools/toggle_aliases.py --dag infra --stages \"$$STAGES\""; \
	if [ -n "$(drop)" ]; then CMD="$$CMD --drop \"$(drop)\""; fi; \
	if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
	if [ -n "$(profile)" ]; then CMD="$$CMD --gtfs-profile \"$(profile)\""; fi; \
	if [ -n "$(osm_release)" ]; then CMD="$$CMD --osm-release \"$(osm_release)\""; fi; \
	if [ -n "$(gtfs_release)" ]; then CMD="$$CMD --gtfs-release \"$(gtfs_release)\""; fi; \
	$(EXEC_SH) "$$CMD"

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
	@if [ -n "$(filter 1 true TRUE yes,$(if $(filter command line,$(origin resume)),$(resume),))" ]; then \
		python3 tools/batch_scheduler.py resume \
			$(if $(filter command line,$(origin lot)),--id "$(lot)",$(if $(filter command line,$(origin id)),--id "$(id)",)) \
			$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin reinv)),$(reinv),)),--reinv,) \
			$(if $(filter 0,$(if $(filter command line,$(origin bg)),$(bg),)),--fg,--bg) \
			$(if $(inv_model),--inv-model "$(inv_model)",) \
			$(if $(run_model),--run-model "$(run_model)",) \
			$(if $(model),--model "$(model)",) \
			$(if $(effort),--effort "$(effort)",); \
	else \
		if [ -z "$(if $(filter command line,$(origin ids)),$(ids),)" ]; then \
			echo "❌ Usage: make batch-plan ids=\"01,02\" [runs=\"run1,run2\"] [lot=<N>] [bg=0|1] [inv_model=gemini-4-neon-high] [run_model=gemini-4-neon-medium] [model=...] [effort=...] | make batch-plan resume=1 [lot=...] [reinv=1] [bg=0|1]"; exit 1; \
		fi; \
		python3 tools/batch_scheduler.py plan --ids "$(if $(filter command line,$(origin ids)),$(ids),)" \
			$(if $(filter command line,$(origin runs)),--runs "$(runs)",) \
			$(if $(filter command line,$(origin lot)),--lot "$(lot)",) \
			$(if $(filter 0,$(if $(filter command line,$(origin bg)),$(bg),)),--fg,--bg) \
			$(if $(inv_model),--inv-model "$(inv_model)",) \
			$(if $(run_model),--run-model "$(run_model)",) \
			$(if $(model),--model "$(model)",) \
			$(if $(effort),--effort "$(effort)",); \
	fi

batch-cancel:
	@TARGET="$(if $(filter command line,$(origin lot)),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -z "$$TARGET" ]; then \
		echo "❌ Usage: make batch-cancel lot=<batch_id|lotN|N> (or id=...)"; exit 1; \
	fi; \
	python3 tools/batch_scheduler.py cancel --id "$$TARGET"

batch-stop:
	@python3 tools/batch_scheduler.py stop

batch-update:
	@TARGET="$(if $(filter command line,$(origin lot)),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -z "$$TARGET" ] || [ -z "$(if $(filter command line,$(origin status)),$(status),)" ]; then \
		echo "❌ Usage: make batch-update lot=\"<batch_id|lotN|N|48,49,50>\" status=<DONE|FAILED|CANCELLED|QUEUED|ABORTED|PENDING|ARCHIVED>"; exit 1; \
	fi; \
	python3 tools/batch_scheduler.py update --lot "$$TARGET" --status "$(if $(filter command line,$(origin status)),$(status),)"

batch-delete:
	@TARGET="$(if $(filter command line,$(origin lot)),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -z "$$TARGET" ]; then \
		echo "❌ Usage: make batch-delete lot=\"<batch_id|lotN|N|48,49>\""; exit 1; \
	fi; \
	python3 tools/batch_scheduler.py delete --lot "$$TARGET"

batch-archive:
	@TARGET="$(if $(filter command line,$(origin lot)),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -z "$$TARGET" ]; then \
		echo "❌ Usage: make batch-archive lot=\"<X-Y|10,12,15-20>\" [dry_run=1] (or id=...)"; exit 1; \
	fi; \
	python3 tools/batch_scheduler.py archive --lot "$$TARGET" $(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin dry_run)),$(dry_run),)),--dry-run,)

batch-status:
	@TARGET="$(if $(filter command line,$(origin lot)),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -n "$$TARGET" ]; then \
		python3 tools/batch_scheduler.py status --lot "$$TARGET"; \
	else \
		python3 tools/batch_scheduler.py status; \
	fi

batch-export-reports:
	@python3 tools/batch_scheduler.py export-reports \
		$(if $(filter command line,$(origin lot)),--lot "$(lot)",$(if $(filter command line,$(origin id)),--lot "$(id)",)) \
		$(if $(filter command line,$(origin out)),--output "$(out)",)

batch-tail:
	@$(MAKE) --no-print-directory batch-status $(if $(filter command line,$(origin lot)),lot="$(lot)",$(if $(filter command line,$(origin id)),id="$(id)",))
	@LATEST=$$(python3 tools/batch_scheduler.py resolve-log $(if $(filter command line,$(origin lot)),--id "$(lot)",$(if $(filter command line,$(origin id)),--id "$(id)",))) && \
	echo "📡 Tailing batch_master.log: $$LATEST (Ctrl+C detaches tail without stopping batch)" && \
	tail -f "$$LATEST"
