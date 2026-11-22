# makefiles/01_pipeline_devex.mk
# VERSION ID: 19

DEFAULT_AGY_INV_MODEL ?= gemini-4-neon-high
DEFAULT_AGY_RUN_MODEL ?= gemini-4-neon-medium

.PHONY: etl activate view night-audit om-agy agy-inv agy-run agy-tail agy-stop batch-plan batch-run batch-status batch-tail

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
#   make agy-inv om=om6 draft=tmp/draft_om6.md [bg=1] [inv_model=gemini-4-neon-high] [model=...] [effort=...] [timeout=14400] [idle_timeout=1800]
#
# Phase 2 (Autonomous In-Place Execution, 4/4 QA Tollgate & Official Smoke-Run):
#   make agy-run om=om6 [bg=1] [run_model=gemini-4-neon-medium] [model=...] [effort=...] [timeout=14400] [idle_timeout=1800]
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
		echo "❌ Usage: make agy-inv om=<om_slug> draft=<path_to_draft> [bg=1] [inv_model=gemini-4-neon-high] [model=...] [effort=...] [timeout=14400] [idle_timeout=1800] [log_file=...] [raw_log_file=...]"; exit 1; \
	fi
	@$(if $(filter 1,$(bg)),mkdir -p tmp/agy_logs && nohup python3 tools/agy_run.py inv --om "$(om)" --draft-file "$(draft)" $(if $(inv_model),--inv-model "$(inv_model)",) $(if $(model),--model "$(model)",) $(if $(effort),--effort "$(effort)",) $(if $(timeout),--timeout "$(timeout)",) $(if $(idle_timeout),--idle-timeout "$(idle_timeout)",) $(if $(log_file),--log-file "$(log_file)",) $(if $(raw_log_file),--raw-log-file "$(raw_log_file)",) </dev/null >/dev/null 2>&1 & PID=$$!; echo "$$PID" > tmp/agy_logs/agy_active.pid; echo "🚀 [AGY-INV BG] Detached PID=$$PID (tmp/agy_logs/agy_active.pid) | Follow: make agy-tail | Stop: make agy-stop",python3 tools/agy_run.py inv --om "$(om)" --draft-file "$(draft)" $(if $(inv_model),--inv-model "$(inv_model)",) $(if $(model),--model "$(model)",) $(if $(effort),--effort "$(effort)",) $(if $(timeout),--timeout "$(timeout)",) $(if $(idle_timeout),--idle-timeout "$(idle_timeout)",) $(if $(log_file),--log-file "$(log_file)",) $(if $(raw_log_file),--raw-log-file "$(raw_log_file)",))

agy-run:
	@if [ -z "$(om)" ]; then \
		echo "❌ Usage: make agy-run om=<om_slug> [bg=1] [run_model=gemini-4-neon-medium] [model=...] [effort=...] [timeout=14400] [idle_timeout=1800] [log_file=...] [raw_log_file=...]"; exit 1; \
	fi
	@$(if $(filter 1,$(bg)),mkdir -p tmp/agy_logs && nohup python3 tools/agy_run.py run --om "$(om)" $(if $(run_model),--run-model "$(run_model)",) $(if $(model),--model "$(model)",) $(if $(effort),--effort "$(effort)",) $(if $(timeout),--timeout "$(timeout)",) $(if $(idle_timeout),--idle-timeout "$(idle_timeout)",) $(if $(log_file),--log-file "$(log_file)",) $(if $(raw_log_file),--raw-log-file "$(raw_log_file)",) </dev/null >/dev/null 2>&1 & PID=$$!; echo "$$PID" > tmp/agy_logs/agy_active.pid; echo "🚀 [AGY-RUN BG] Detached PID=$$PID (tmp/agy_logs/agy_active.pid) | Follow: make agy-tail | Stop: make agy-stop",python3 tools/agy_run.py run --om "$(om)" $(if $(run_model),--run-model "$(run_model)",) $(if $(model),--model "$(model)",) $(if $(effort),--effort "$(effort)",) $(if $(timeout),--timeout "$(timeout)",) $(if $(idle_timeout),--idle-timeout "$(idle_timeout)",) $(if $(log_file),--log-file "$(log_file)",) $(if $(raw_log_file),--raw-log-file "$(raw_log_file)",))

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
	@if [ -z "$(ids)" ]; then \
		echo "❌ Usage: make batch-plan ids=\"01,02\" [runs=\"run1,run2\"] [lot=<N>] [inv_model=gemini-4-neon-high] [run_model=gemini-4-neon-medium] [model=...] [effort=...]"; exit 1; \
	fi
	@python3 tools/batch_scheduler.py plan --ids "$(ids)" $(if $(runs),--runs "$(runs)",) $(if $(lot),--lot "$(lot)",) $(if $(inv_model),--inv-model "$(inv_model)",) $(if $(run_model),--run-model "$(run_model)",) $(if $(model),--model "$(model)",) $(if $(effort),--effort "$(effort)",)

batch-run:
	@if [ -z "$(id)" ]; then \
		echo "❌ Usage: make batch-run id=<batch_id_or_path> [resume=1] [reinv=1] [bg=0] [inv_model=...] [run_model=...] [model=...] [effort=...]"; exit 1; \
	fi
	@$(if $(inv_model),BATCH_INV_MODEL="$(inv_model)",) $(if $(run_model),BATCH_RUN_MODEL="$(run_model)",) $(if $(model),BATCH_MODEL="$(model)",) $(if $(effort),BATCH_EFFORT="$(effort)",) python3 tools/batch_scheduler.py run --id "$(id)" $(if $(filter 1,$(resume)),--resume,) $(if $(filter 1,$(reinv)),--reinv,) $(if $(filter 0,$(bg)),,--bg) $(if $(inv_model),--inv-model "$(inv_model)",) $(if $(run_model),--run-model "$(run_model)",) $(if $(model),--model "$(model)",) $(if $(effort),--effort "$(effort)",)

batch-status:
	@python3 -c 'import os, sys; from pathlib import Path; import pyarrow.parquet as pq; from core.utils.utils_stats import format_ascii_table; \
raw = "$(id)".strip(); base = Path("data/batches"); \
cands = ([Path(raw)] if Path(raw).is_dir() else ([base / raw] if (base / raw).is_dir() else [])) if raw else sorted([d for d in base.glob("ISO_*_lot*") if d.is_dir()]); \
(print(f"⚪ [BATCH STATUS] No batch directory found (id={raw!r})." if raw else "⚪ [BATCH STATUS] No batch found in data/batches/ISO_*_lot*.") or sys.exit(0)) if not cands else None; \
bdir = cands[-1]; alive_pid = None; pfs = (bdir / "batch.pid",) if raw else (bdir / "batch.pid", base / "batch_active.pid"); \
[alive_pid := int(txt) for pf in pfs if alive_pid is None and pf.is_file() and (txt := pf.read_text(encoding="utf-8", errors="replace").strip()).isdigit() and not os.system(f"kill -0 {txt} 2>/dev/null")]; \
print(f"🟢 [BATCH STATUS] Active batch runner PID={alive_pid} (RUNNING)" if alive_pid else f"⚪ [BATCH STATUS] Batch {bdir.name} (IDLE / FINISHED)"); \
sp = bdir / "batch_state.parquet"; \
rows = pq.read_table(sp).to_pylist() if sp.is_file() else []; \
headers = ("SEQ", "ID", "SLUG", "STATUS", "STARTED_AT", "ENDED_AT", "DURATION_S", "COMMIT", "EXIT"); \
t_rows = [(str(r["seq"]), str(r["source_id"]), str(r["slug"]), str(r["status"]), str(r["started_at"]), str(r["ended_at"]), "%.2f" % float(r["duration_s"]), str(r["commit_sha"]), str(r["exit_code"])) for r in rows]; \
print(format_ascii_table(headers, t_rows)) if sp.is_file() else print(f"⚠️ No batch_state.parquet found in {bdir.as_posix()}")'

batch-tail:
	@$(MAKE) --no-print-directory batch-status id="$(id)"
	@if [ -n "$(id)" ]; then \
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
