# makefiles/01_pipeline_devex.mk
# VERSION ID: 10

.PHONY: etl activate view night-audit om-agy agy-inv agy-run

etl:
	@echo "=================================================="
	@echo "🚀 RUNNING GEO ETL PIPELINE..."
	@echo "=================================================="
	@$(EXEC_PY) main.py

activate:
	@if [ -z "$(aliases)" ]; then echo "❌ Usage : make activate aliases=\"0-52\" [release=...] [dataset=...] [toi=...]"; exit 1; fi
	@CMD="python tools/toggle_aliases.py --aliases \"$(aliases)\""; \
	if [ -n "$(release)" ]; then CMD="$$CMD --release \"$(release)\""; fi; \
	if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
	if [ -n "$(dataset)" ]; then CMD="$$CMD --dataset \"$(dataset)\""; fi; \
	$(EXEC_SH) "$$CMD"

view:
	@if [ -n "$(h3)" ]; then \
		$(EXEC_SH) "python tools/qa_viewer.py --h3 \"$(h3)\""; \
	elif [ -n "$(geojson)" ]; then \
		$(EXEC_SH) "python tools/qa_viewer.py --geojson '$(subst ",\",$(geojson))'"; \
	else \
		echo "❌ Usage: make view h3=\"XXX\" or make view geojson='{...}'"; exit 1; \
	fi

night-audit:
	@echo "=================================================="
	@echo "🌙 RUNNING HEADLESS NIGHT AUDITOR (AGY CLI)..."
	@echo "=================================================="
	@$(EXEC_PY_HEADLESS) tools/night_auditor.py \
		$(if $(run),--run-dir "$(run)",) \
		$(if $(missions),--missions "$(missions)",) \
		$(if $(model),--model "$(model)",) \
		$(if $(effort),--effort "$(effort)",)

om-agy:
	@echo "=================================================="
	@echo "🤖 RUNNING HEADLESS OM ORCHESTRATOR (AGY CLI)..."
	@echo "=================================================="
	@$(EXEC_PY_HEADLESS) tools/run_om_agy.py \
		$(if $(file),--export-file "$(file)",) \
		$(if $(model),--model "$(model)",) \
		$(if $(effort),--effort "$(effort)",) \
		$(if $(s),--session "$(s)",) \
		$(if $(retries),--max-retries "$(retries)",) \
		$(if $(interactive),--interactive,) \
		$(if $(no_patch),--no-patch,)

# ==============================================================================
# NON-INTERACTIVE ANTIGRAVITY CLI (AGY) TWO-PHASE WORKFLOW (PTY RUNNER)
# ==============================================================================
# Phase 1 (Investigation & OM Drafting in docs/v<VERSION>/prompt_initio.txt):
#   make agy-inv om=om6 draft=tmp/draft_om6.md [model=gemini-4-argon-high] [effort=high] [timeout=7200] [idle_timeout=900]
#
# Phase 2 (Autonomous In-Place Execution, 4/4 QA Tollgate & Official Smoke-Run):
#   make agy-run om=om6 [model=gemini-4-argon-high] [effort=high] [timeout=7200] [idle_timeout=900]
#
# Execution Rules:
# - Default model is gemini-4-argon-high (effort=high). Override with model=...
# - Dual timeout guardrails: idle_timeout=900.0s (inactivity, overrideable via
#   idle_timeout=... or AGY_IDLE_TIMEOUT) & max_timeout=7200.0s (overrideable via
#   timeout=... or AGY_TIMEOUT).
# - Pipeline smoke-runs triggered during Phase 2 always run through the official
#   dispatcher (`make activate aliases="..." toi=uccle_churchill dataset=uccle_churchill && make etl`)
#   or stage executors (`exec_<stage>.py`).
# - Zero automatic full codebase export: `make export` (`tmp/export_geo-etl_full_v*.txt`)
#   is never invoked by `agy-inv` or `agy-run` (only `sync_repo_tree()` updates
#   `tmp/repo_tree.txt` at the 4 bounds); `make export` remains a manual on-demand target.
# - Every `make agy-run om=<om>` execution persists a structured Markdown report in
#   `tmp/audit_report_<om>.md` (or `tmp/report_<om>.md`).
# - Dual timestamped PTY logs (clean stream .thinking.log & raw stream .raw.log):
#   tmp/agy_logs/v<VERSION>_<om>_<inv|run>_<YYYYMMDD_HHMMSS>.{thinking,raw}.log
# ==============================================================================
agy-inv:
	@if [ -z "$(om)" ] || [ -z "$(draft)" ]; then \
		echo "❌ Usage: make agy-inv om=<om_slug> draft=<path_to_draft> [model=gemini-4-argon-high] [effort=high] [timeout=7200] [idle_timeout=900]"; exit 1; \
	fi
	@python3 tools/agy_run.py inv --om "$(om)" --draft-file "$(draft)" \
		$(if $(model),--model "$(model)",) \
		$(if $(effort),--effort "$(effort)",) \
		$(if $(timeout),--timeout "$(timeout)",) \
		$(if $(idle_timeout),--idle-timeout "$(idle_timeout)",)

agy-run:
	@if [ -z "$(om)" ]; then \
		echo "❌ Usage: make agy-run om=<om_slug> [model=gemini-4-argon-high] [effort=high] [timeout=7200] [idle_timeout=900]"; exit 1; \
	fi
	@python3 tools/agy_run.py run --om "$(om)" \
		$(if $(model),--model "$(model)",) \
		$(if $(effort),--effort "$(effort)",) \
		$(if $(timeout),--timeout "$(timeout)",) \
		$(if $(idle_timeout),--idle-timeout "$(idle_timeout)",)
