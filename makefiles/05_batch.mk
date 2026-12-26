# makefiles/05_batch.mk

.PHONY: batch-plan batch-resume batch-cancel batch-stop batch-update batch-delete batch-archive batch-status batch-export-reports batch-tail batch-agy-clean

# ==============================================================================
# UNIFIED BATCH SCHEDULER & ANTIGRAVITY CLI (AGY) WORKFLOW ([TOOL-DEVEX-04/07/16])
# ==============================================================================
# Delegates all batch orchestration commands to the autonomous
# orchestrator (`orchestrator/tools/batch_scheduler.py` via `PYTHONPATH=$(CURDIR)/orchestrator python3 -P`).
# `make batch-plan` is the canonical planning entrypoint (including single-mission
# runs such as `make batch-plan ids="95"` and multi-target options `target=`,
# `om_targets=`, `no_start=1`), while `make batch-resume` provides a direct
# ergonomic entrypoint unified with `make batch-plan resume=1`. `orchestrator/tools/agy_run.py`
# is an internal PTY runner invoked exclusively by `run_batch.sh`; all session artifacts
# (isolated `prompt_initio.txt`, logs, `final_report.md`, `resume_context.md`) reside in
# `data/batches/<BATCH_ID>/<seq>__<id>_<slug>/` (only `tmp/repo_tree.txt` via `make tree`
# is produced under `tmp/` during autonomous execution). Bounded self-healing
# ([TOOL-DEVEX-16]) runs Tier-1 deterministic fixes, Tier-2 headless LLM retries via
# `orchestrator/tools/batch_scheduler.py heal` (`batch.max_self_heal_attempts`, `batch.self_heal_timeout_sec`),
# and Layer-3 worker auto-resume (`batch.max_auto_resume`, `resume_context.md`), logging
# JSONL events to `self_heal_events.jsonl`.
# ==============================================================================

# Purpose: Plan, queue, start, or resume an autonomous mission batch via orchestrator/tools/batch_scheduler.py
# Examples:
#   make batch-plan ids="136"
#   make batch-plan ids="050" target=isfyou-builder
#   make batch-plan ids="006" target=orchestrator bg=0
#   make batch-plan ids="001" om_targets="003,015" no_start=1
#   make batch-plan ids="136" timeout=43200 idle_timeout=1800
#   make batch-plan ids="136" head=1
#   make batch-plan ids="136" after=127.7
#   make batch-plan ids="134,135,136" runs="ISO_20261127T113525_2026-10-21.0_brussels_brussels"
#   make batch-plan resume=1 lot=94.1
batch-plan:
	@if [ -n "$(filter 1 true TRUE yes,$(if $(filter command line,$(origin resume)),$(resume),))" ]; then \
		PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/batch_scheduler.py resume \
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
			echo "❌ Usage: make batch-plan ids=\"001,002\" [target=<name>] [om_targets=\"002,004|all\"] [runs=\"run1,run2\"] [lot=<N>] [head=1 | after=<lot>] [no_start=1] [bg=0|1] [inv_model=gemini-4-neon-high] [run_model=gemini-4-neon-medium] [model=...] [effort=...] [timeout=<sec>] [idle_timeout=<sec>] | make batch-plan resume=1 [lot=<N|N.M|N,>] [reinv=1] [bg=0|1] [timeout=<sec>] [idle_timeout=<sec>]"; exit 1; \
		fi; \
		PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/batch_scheduler.py plan --ids "$(if $(filter command line,$(origin ids)),$(ids),)" \
			$(if $(filter command line,$(origin target)),--target "$(target)",) \
			$(if $(filter command line,$(origin om_targets)),--om-targets "$(om_targets)",) \
			$(if $(filter command line,$(origin runs)),--runs "$(runs)",) \
			$(if $(filter command line,$(origin lot)),--lot "$(lot)",) \
			$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin head)),$(head),)),--head,) \
			$(if $(filter command line,$(origin after)),--after "$(after)",) \
			$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin no_start)),$(no_start),)),--no-start,) \
			$(if $(filter 0,$(if $(filter command line,$(origin bg)),$(bg),)),--fg,--bg) \
			$(if $(filter command line,$(origin inv_model)),--inv-model "$(inv_model)",) \
			$(if $(filter command line,$(origin run_model)),--run-model "$(run_model)",) \
			$(if $(filter command line,$(origin model)),--model "$(model)",) \
			$(if $(filter command line,$(origin effort)),--effort "$(effort)",) \
			$(if $(filter command line,$(origin timeout)),--timeout "$(timeout)",) \
			$(if $(filter command line,$(origin idle_timeout)),--idle-timeout "$(idle_timeout)",); \
	fi

# Purpose: Resume the latest FAILED/ABORTED (or targeted) batch lot via orchestrator/tools/batch_scheduler.py resume (unified with make batch-plan resume=1)
# Examples:
#   make batch-resume
#   make batch-resume lot=94.1
#   make batch-resume lot=94.1 reinv=1 bg=0
#   make batch-resume lot=94.1 timeout=43200 idle_timeout=1800
batch-resume:
	@PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/batch_scheduler.py resume \
		$(if $(filter command line,$(origin lot)),--id "$(lot)",$(if $(filter command line,$(origin id)),--id "$(id)",)) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin reinv)),$(reinv),)),--reinv,) \
		$(if $(filter 0,$(if $(filter command line,$(origin bg)),$(bg),)),--fg,--bg) \
		$(if $(filter command line,$(origin inv_model)),--inv-model "$(inv_model)",) \
		$(if $(filter command line,$(origin run_model)),--run-model "$(run_model)",) \
		$(if $(filter command line,$(origin model)),--model "$(model)",) \
		$(if $(filter command line,$(origin effort)),--effort "$(effort)",) \
		$(if $(filter command line,$(origin timeout)),--timeout "$(timeout)",) \
		$(if $(filter command line,$(origin idle_timeout)),--idle-timeout "$(idle_timeout)",)

# Purpose: Cancel one or more QUEUED batch lots, remove their directories, and print their replay commands
# Examples:
#   make batch-cancel lot=94.1
#   make batch-cancel lot=94.1,
batch-cancel:
	@TARGET="$(if $(filter command line,$(origin lot)),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -z "$$TARGET" ]; then \
		echo "❌ Usage: make batch-cancel lot=<batch_id|lotN[.M]|N[.M]|N[.M],> (or id=...)"; exit 1; \
	fi; \
	PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/batch_scheduler.py cancel --id "$$TARGET"

# Purpose: Stop the active batch worker or targeted lot family (cascade lot<N>.*) and reconcile batch_state.parquet to ABORTED
# Examples:
#   make batch-stop
#   make batch-stop lot=106
#   make batch-stop lot=106.0
batch-stop:
	@TARGET="$(if $(filter command line,$(origin lot)),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -n "$$TARGET" ]; then \
		PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/batch_scheduler.py stop --lot "$$TARGET"; \
	else \
		PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/batch_scheduler.py stop; \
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
	PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/batch_scheduler.py update --lot "$$TARGET" --status "$(if $(filter command line,$(origin status)),$(status),)"

# Purpose: Atomically delete one or more non-active batch lots and print their replay command
# Examples:
#   make batch-delete lot="94.1"
#   make batch-delete lot=94.1,
batch-delete:
	@TARGET="$(if $(filter command line,$(origin lot)),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -z "$$TARGET" ]; then \
		echo "❌ Usage: make batch-delete lot=\"<batch_id|lotN[.M]|N[.M]|94.1-94.3|N[.M],>\""; exit 1; \
	fi; \
	PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/batch_scheduler.py delete --lot "$$TARGET"

# Purpose: Archive non-RUNNING batch lots to data/batches/_archive/ without touching docs/missions/
# Examples:
#   make batch-archive lot="94.1-94.3" dry_run=1
#   make batch-archive lot=94, dry_run=1
batch-archive:
	@TARGET="$(if $(filter command line,$(origin lot)),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -z "$$TARGET" ]; then \
		echo "❌ Usage: make batch-archive lot=\"<X[.m]-Y[.n]|94.1,94.2|N[.M],>\" [dry_run=1] (or id=...)"; exit 1; \
	fi; \
	PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/batch_scheduler.py archive --lot "$$TARGET" $(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin dry_run)),$(dry_run),)),--dry-run,)

# Purpose: Display recent batch lots or filtered multi-lot status/details ordered by execution RANK including TARGET, DURATION_M, PASSES, EST_TOK, KV% and SELF-HEAL T1/T2/AR summary
# Examples:
#   make batch-status
#   make batch-status lot=94.1
#   make batch-status lot=94,
batch-status:
	@TARGET="$(if $(filter command line,$(origin lot)),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -n "$$TARGET" ]; then \
		PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/batch_scheduler.py status --lot "$$TARGET"; \
	else \
		PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/batch_scheduler.py status; \
	fi

# Purpose: Export batch status, step details, and final reports including DURATION_M, PASSES, EST_TOK and KV%
# Examples:
#   make batch-export-reports
#   make batch-export-reports lot=94.1-94.3
batch-export-reports:
	@PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/batch_scheduler.py export-reports \
		$(if $(filter command line,$(origin lot)),--lot "$(lot)",$(if $(filter command line,$(origin id)),--lot "$(id)",)) \
		$(if $(filter command line,$(origin out)),--output "$(out)",$(if $(filter command line,$(origin output)),--output "$(output)",))

# Purpose: Follow live batch_master.log output for the active or targeted batch lot
# Examples:
#   make batch-tail
#   make batch-tail lot=94.1
batch-tail:
	@$(MAKE) --no-print-directory batch-status $(if $(filter command line,$(origin lot)),lot="$(lot)",$(if $(filter command line,$(origin id)),id="$(id)",))
	@LATEST=$$(PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/batch_scheduler.py resolve-log $(if $(filter command line,$(origin lot)),--id "$(lot)",$(if $(filter command line,$(origin id)),--id "$(id)",))) && \
	echo "📡 Tailing batch_master.log: $$LATEST (Ctrl+C detaches tail without stopping batch)" && \
	tail -f "$$LATEST"

# Purpose: Clean old Antigravity CLI conversations and orphan brain directories (prune_orphans=1, min_age_hours=, compact=1) via orchestrator/tools/batch_scheduler.py agy-clean
# Examples:
#   make batch-agy-clean
#   make batch-agy-clean keep_recent=100 dry_run=1
#   make batch-agy-clean keep_recent=50 compact=1
#   make batch-agy-clean prune_orphans=1 min_age_hours=24 dry_run=1
batch-agy-clean:
	@PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/batch_scheduler.py agy-clean \
		$(if $(filter command line,$(origin keep_recent)),--keep-recent "$(keep_recent)",) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin compact)),$(compact),)),--compact,) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin dry_run)),$(dry_run),)),--dry-run,) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin prune_orphans)),$(prune_orphans),)),--prune-orphan-brains,) \
		$(if $(filter command line,$(origin min_age_hours)),--min-age-hours "$(min_age_hours)",)
