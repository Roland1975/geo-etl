# makefiles/01_pipeline_devex.mk

DEFAULT_AGY_INV_MODEL ?= gemini-4-neon-high
DEFAULT_AGY_RUN_MODEL ?= gemini-4-neon-medium

.PHONY: etl activate infra infra-activate view agy-inv agy-run agy-tail agy-stop batch-plan batch-cancel batch-stop batch-status batch-export-reports batch-tail

etl:
	@echo "=================================================="
	@echo "🚀 RUNNING GEO ETL PIPELINE..."
	@echo "=================================================="
	@$(EXEC_PY) main.py $(if $(dag),--dag "$(dag)",)

activate:
	@if [ -z "$(aliases)" ]; then echo "❌ Usage : make activate aliases=\"0-52\" [dag=iso] [release=...] [dataset=...] [toi=...]"; exit 1; fi
	@CMD="python tools/toggle_aliases.py --aliases \"$(aliases)\""; \
	if [ -n "$(dag)" ]; then CMD="$$CMD --dag \"$(dag)\""; fi; \
	if [ -n "$(release)" ]; then CMD="$$CMD --release \"$(release)\""; fi; \
	if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
	if [ -n "$(dataset)" ]; then CMD="$$CMD --dataset \"$(dataset)\""; fi; \
	$(EXEC_SH) "$$CMD"

infra:
	@echo "=================================================="
	@echo "🏗️  RUNNING GEO ETL INFRA DAG..."
	@echo "=================================================="
	@$(EXEC_PY) main.py --dag infra

infra-activate:
	@if [ -z "$(aliases)" ]; then echo "❌ Usage : make infra-activate aliases=\"0-40\" [toi=...] [osm_release=...] [gtfs_release=...]"; exit 1; fi
	@CMD="python tools/toggle_aliases.py --dag infra --aliases \"$(aliases)\""; \
	if [ -n "$(toi)" ]; then CMD="$$CMD --toi \"$(toi)\""; fi; \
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
# NON-INTERACTIVE ANTIGRAVITY CLI (AGY) TWO-PHASE WORKFLOW (PTY RUNNER)
# ==============================================================================
# Phase 1 (Investigation & OM Drafting in isolated prompt_initio.txt — data/batches/... or tmp/agy_logs/prompt_initio_<om>.txt; docs/v<VERSION>/prompt_initio.txt is immutable):
#   make agy-inv om=om6 draft=tmp/draft_om6.md [prompt_file=...] [bg=1] [inv_model=gemini-4-neon-high] [model=...] [effort=...] [timeout=14400] [idle_timeout=1800]
#
# Phase 2 (Autonomous In-Place Execution, 4/4 QA Tollgate & Official Smoke-Run):
#   make agy-run om=om6 [prompt_file=...] [bg=1] [run_model=gemini-4-neon-medium] [model=...] [effort=...] [timeout=14400] [idle_timeout=1800]
#
# Detached Background Monitoring & Control:
#   make agy-tail
#   make agy-stop
#
# Execution Rules:
# - Default inv_model is gemini-4-neon-high and run_model is gemini-4-neon-medium (effort auto-deduced from model suffix). Override with inv_model=..., run_model=..., or model=...
# - Intrinsic SIGHUP resilience (`signal.SIG_IGN`, `start_new_session=True`,
#   and `OSError`-tolerant `_emit_dual`) + optional detached background mode
#   `bg=1` (`nohup ... </dev/null >/dev/null 2>&1 &`, PID stored in
#   `tmp/agy_logs/agy_active.pid`).
# - Dual timeout guardrails: idle_timeout=1800.0s (inactivity, overrideable via
#   idle_timeout=... or AGY_IDLE_TIMEOUT) & max_timeout=14400.0s (overrideable via
#   timeout=... or AGY_TIMEOUT).
# - Pipeline smoke-runs & iso-perimeter replays triggered during Phase 2 always run
#   through the official dispatcher (`make activate aliases="..." release=<r> dataset=<d> toi=<t> && make etl`
#   for each distinct target_runs triplet + `make capsule-inspect run=<new_run> compare=<ref_run>`,
#   or fallback `toi=uccle_churchill dataset=uccle_churchill`) or stage executors (`exec_<stage>.py`).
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
		echo "❌ Usage: make agy-inv om=<om_slug> draft=<path_to_draft> [prompt_file=...] [bg=1] [inv_model=gemini-4-neon-high] [model=...] [effort=...] [timeout=14400] [idle_timeout=1800] [log_file=...] [raw_log_file=...]"; exit 1; \
	fi
	@$(if $(filter 1,$(bg)),mkdir -p tmp/agy_logs && nohup python3 tools/agy_run.py inv --om "$(om)" --draft-file "$(draft)" $(if $(inv_model),--inv-model "$(inv_model)",) $(if $(model),--model "$(model)",) $(if $(effort),--effort "$(effort)",) $(if $(timeout),--timeout "$(timeout)",) $(if $(idle_timeout),--idle-timeout "$(idle_timeout)",) $(if $(log_file),--log-file "$(log_file)",) $(if $(raw_log_file),--raw-log-file "$(raw_log_file)",) $(if $(prompt_file),--prompt-file "$(prompt_file)",) </dev/null >/dev/null 2>&1 & PID=$$!; echo "$$PID" > tmp/agy_logs/agy_active.pid; echo "🚀 [AGY-INV BG] Detached PID=$$PID (tmp/agy_logs/agy_active.pid) | Follow: make agy-tail | Stop: make agy-stop",python3 tools/agy_run.py inv --om "$(om)" --draft-file "$(draft)" $(if $(inv_model),--inv-model "$(inv_model)",) $(if $(model),--model "$(model)",) $(if $(effort),--effort "$(effort)",) $(if $(timeout),--timeout "$(timeout)",) $(if $(idle_timeout),--idle-timeout "$(idle_timeout)",) $(if $(log_file),--log-file "$(log_file)",) $(if $(raw_log_file),--raw-log-file "$(raw_log_file)",) $(if $(prompt_file),--prompt-file "$(prompt_file)",))

agy-run:
	@if [ -z "$(om)" ]; then \
		echo "❌ Usage: make agy-run om=<om_slug> [prompt_file=...] [bg=1] [run_model=gemini-4-neon-medium] [model=...] [effort=...] [timeout=14400] [idle_timeout=1800] [log_file=...] [raw_log_file=...]"; exit 1; \
	fi
	@$(if $(filter 1,$(bg)),mkdir -p tmp/agy_logs && nohup python3 tools/agy_run.py run --om "$(om)" $(if $(run_model),--run-model "$(run_model)",) $(if $(model),--model "$(model)",) $(if $(effort),--effort "$(effort)",) $(if $(timeout),--timeout "$(timeout)",) $(if $(idle_timeout),--idle-timeout "$(idle_timeout)",) $(if $(log_file),--log-file "$(log_file)",) $(if $(raw_log_file),--raw-log-file "$(raw_log_file)",) $(if $(prompt_file),--prompt-file "$(prompt_file)",) </dev/null >/dev/null 2>&1 & PID=$$!; echo "$$PID" > tmp/agy_logs/agy_active.pid; echo "🚀 [AGY-RUN BG] Detached PID=$$PID (tmp/agy_logs/agy_active.pid) | Follow: make agy-tail | Stop: make agy-stop",python3 tools/agy_run.py run --om "$(om)" $(if $(run_model),--run-model "$(run_model)",) $(if $(model),--model "$(model)",) $(if $(effort),--effort "$(effort)",) $(if $(timeout),--timeout "$(timeout)",) $(if $(idle_timeout),--idle-timeout "$(idle_timeout)",) $(if $(log_file),--log-file "$(log_file)",) $(if $(raw_log_file),--raw-log-file "$(raw_log_file)",) $(if $(prompt_file),--prompt-file "$(prompt_file)",))

agy-tail:
	@if [ -f tmp/agy_logs/agy_active.pid ]; then \
		PID=$$(cat tmp/agy_logs/agy_active.pid 2>/dev/null | tr -d '[:space:]'); \
		if [ -n "$$PID" ] && kill -0 "$$PID" 2>/dev/null; then \
			echo "🟢 [AGY STATUS] Active detached runner PID=$$PID (RUNNING)"; \
		else \
			echo "⚪ [AGY STATUS] Last recorded PID=$$PID (FINISHED / NOT RUNNING)"; \
		fi; \
	else \
		echo "⚪ [AGY STATUS] No tmp/agy_logs/agy_active.pid file found"; \
	fi; \
	LATEST=$$(for f in $$(ls -1t tmp/agy_logs/*.thinking.log data/batches/ISO_*/*__*/*_thinking.log 2>/dev/null); do [ -s "$$f" ] && echo "$$f" && break; done); \
	[ -z "$$LATEST" ] && LATEST=$$(ls -1t tmp/agy_logs/*.thinking.log data/batches/ISO_*/*__*/*_thinking.log 2>/dev/null | head -n 1); \
	if [ -z "$$LATEST" ]; then \
		echo "❌ No thinking log found in tmp/agy_logs/*.thinking.log or data/batches/ISO_*/*__*/*_thinking.log"; exit 1; \
	fi; \
	echo "📡 Tailing latest thinking log: $$LATEST (Ctrl+C detaches tail without stopping AGY)"; \
	tail -f "$$LATEST"

agy-stop:
	@if [ -f tmp/agy_logs/agy_active.pid ]; then \
		PID=$$(cat tmp/agy_logs/agy_active.pid 2>/dev/null | tr -d '[:space:]'); \
		if [ -n "$$PID" ] && kill -0 "$$PID" 2>/dev/null; then \
			echo "🛑 Stopping active AGY runner PID=$$PID and child processes..."; \
			pkill -TERM -P "$$PID" 2>/dev/null || true; \
			kill -TERM -"$$PID" 2>/dev/null || kill -TERM "$$PID" 2>/dev/null || true; \
			rm -f tmp/agy_logs/agy_active.pid; \
			echo "✅ AGY runner PID=$$PID stopped and tmp/agy_logs/agy_active.pid removed."; \
		else \
			rm -f tmp/agy_logs/agy_active.pid; \
			echo "⚪ Process PID=$$PID is already finished; cleaned up tmp/agy_logs/agy_active.pid."; \
		fi; \
	else \
		rm -f tmp/agy_logs/agy_active.pid; \
		echo "⚪ No active AGY runner PID file (tmp/agy_logs/agy_active.pid)."; \
	fi

batch-plan:
	@if [ "$(filter 1,$(resume))" = "1" ]; then \
		python3 tools/batch_scheduler.py resume \
			$(if $(filter command line,$(origin id)),--id "$(id)",) \
			$(if $(filter 1,$(reinv)),--reinv,) \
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
	@if [ -n "$(if $(filter command line,$(origin id)),$(id),)" ]; then \
		if [ -f "$(id)/batch_master.log" ]; then LATEST="$(id)/batch_master.log"; \
		elif [ -f "data/batches/$(id)/batch_master.log" ]; then LATEST="data/batches/$(id)/batch_master.log"; \
		else LATEST=""; fi; \
	else \
		LATEST=$$(ls -1t data/batches/ISO_*/batch_master.log 2>/dev/null | head -n 1); \
	fi; \
	if [ -z "$$LATEST" ]; then \
		echo "❌ No batch_master.log found in data/batches/ISO_*/batch_master.log"; exit 1; \
	fi; \
	echo "📡 Tailing latest batch_master.log: $$LATEST (Ctrl+C detaches tail without stopping batch)"; \
	tail -f "$$LATEST"
