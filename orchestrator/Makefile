# Makefile
# [ORCH-ARC-01] [ORCH-BATCH-01] Autonomous orchestrator QA, OM, and multi-target batch CLI (100% EN)

.DEFAULT_GOAL := help
PYTHON := python3 -P
PYTHONPATH := $(CURDIR)

.PHONY: help mypy test sync-headers budget tree check-q clean \
	om-read om-plan om-write om-lint \
	batch-plan batch-status batch-resume batch-stop batch-cancel batch-archive batch-export-reports batch-agy-clean

help:
	@echo "orchestrator targets:"
	@echo "  make help                  Display available Makefile targets"
	@echo "  make mypy                  Run mypy static type analysis on config, tools, and tests"
	@echo "  make test [k=expr]         Run pytest test suite (optional -k filter)"
	@echo "  make sync-headers          Realign 1-line relative-path headers (fast --no-tree mode)"
	@echo "  make budget                Verify fractal line ceilings and mixin def budgets"
	@echo "  make tree                  Generate AST-summarized workspace inventory in tmp/repo_tree.txt"
	@echo "  make check-q               Run combined QA tollgate (budget + mypy + pytest)"
	@echo "  make clean                 Remove mypy, pytest, and Python bytecode caches"
	@echo ""
	@echo "OM management targets:"
	@echo "  make om-read slug=<slug>   Scaffold/assemble a READ_ONLY mission [target= body= from_lot= title= dryrun=1]"
	@echo "  make om-plan slug=<slug>   Scaffold/assemble a READ_ONLY_PLAN mission [target= body= from_lot= title= dryrun=1]"
	@echo "  make om-write slug=<slug>  Scaffold/assemble a WRITE_COMMIT mission [target= body= from_lot= title= dryrun=1]"
	@echo "  make om-lint               Lint a mission file [target= id= lot= file=]"
	@echo ""
	@echo "Batch scheduler targets:"
	@echo "  make batch-plan ids=\"...\"  Plan/queue/start a batch [target= om_targets=\"002,004|all\" runs= lot= head=1|after= no_start=1 bg=0|1]"
	@echo "  make batch-status          Display batch queue status [lot=|id=]"
	@echo "  make batch-resume          Resume latest FAILED/ABORTED/QUEUED or targeted batch [lot=|id= reinv=1 bg=0|1]"
	@echo "  make batch-stop            Stop active batch worker or targeted lot family [lot=|id=]"
	@echo "  make batch-cancel lot=...  Cancel QUEUED batch lot(s) [lot=|id=]"
	@echo "  make batch-archive lot=... Archive non-RUNNING batch lot(s) [lot=|id= dry_run=1]"
	@echo "  make batch-export-reports  Export batch status and final reports [lot=|id= out=|output=]"
	@echo "  make batch-agy-clean       Clean old AGY conversations [keep_recent= compact=1 dry_run=1 prune_orphans=1 min_age_hours=]"

mypy:
	@PYTHONPATH=$(CURDIR) $(PYTHON) -m mypy --config-file mypy.ini config tools tests

test:
	@if [ -n "$(k)" ]; then \
		PYTHONPATH=$(CURDIR) $(PYTHON) -m pytest -c pytest.ini tests/ -k "$(k)"; \
	else \
		PYTHONPATH=$(CURDIR) $(PYTHON) -m pytest -c pytest.ini tests/; \
	fi

sync-headers:
	@PYTHONPATH=$(CURDIR) $(PYTHON) tools/sync_headers.py --no-tree

budget:
	@PYTHONPATH=$(CURDIR) $(PYTHON) tools/export_codebase.py --budget

tree:
	@PYTHONPATH=$(CURDIR) $(PYTHON) tools/export_codebase.py --tree-only

check-q: budget mypy test

clean:
	rm -rf .mypy_cache .pytest_cache
	find config tools tests -type d -name "__pycache__" -exec rm -rf {} +

om-read:
	@SLUG="$(if $(filter command line,$(origin slug)),$(slug),)"; \
	if [ -z "$$SLUG" ]; then echo "❌ Usage: make om-read slug=<snake_case> [target=<name>] [body=<path>] [from_lot=<N.M,...>] [title=\"...\"] [dryrun=1]"; exit 1; fi; \
	PYTHONPATH=$(CURDIR) $(PYTHON) tools/om_manager.py read --slug "$$SLUG" \
		$(if $(filter command line,$(origin target)),--target "$(target)",) \
		$(if $(filter command line,$(origin body)),--body "$(body)",) \
		$(if $(filter command line,$(origin from_lot)),--from-lot "$(from_lot)",) \
		$(if $(filter command line,$(origin title)),--title "$(title)",) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin dryrun)),$(dryrun),)),--dryrun,)

om-plan:
	@SLUG="$(if $(filter command line,$(origin slug)),$(slug),)"; \
	if [ -z "$$SLUG" ]; then echo "❌ Usage: make om-plan slug=<snake_case> [target=<name>] [body=<path>] [from_lot=<N.M,...>] [title=\"...\"] [dryrun=1]"; exit 1; fi; \
	PYTHONPATH=$(CURDIR) $(PYTHON) tools/om_manager.py plan --slug "$$SLUG" \
		$(if $(filter command line,$(origin target)),--target "$(target)",) \
		$(if $(filter command line,$(origin body)),--body "$(body)",) \
		$(if $(filter command line,$(origin from_lot)),--from-lot "$(from_lot)",) \
		$(if $(filter command line,$(origin title)),--title "$(title)",) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin dryrun)),$(dryrun),)),--dryrun,)

om-write:
	@SLUG="$(if $(filter command line,$(origin slug)),$(slug),)"; \
	if [ -z "$$SLUG" ]; then echo "❌ Usage: make om-write slug=<snake_case> [target=<name>] [body=<path>] [from_lot=<N.M,...>] [title=\"...\"] [dryrun=1]"; exit 1; fi; \
	PYTHONPATH=$(CURDIR) $(PYTHON) tools/om_manager.py write --slug "$$SLUG" \
		$(if $(filter command line,$(origin target)),--target "$(target)",) \
		$(if $(filter command line,$(origin body)),--body "$(body)",) \
		$(if $(filter command line,$(origin from_lot)),--from-lot "$(from_lot)",) \
		$(if $(filter command line,$(origin title)),--title "$(title)",) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin dryrun)),$(dryrun),)),--dryrun,)

om-lint:
	@PYTHONPATH=$(CURDIR) $(PYTHON) tools/om_manager.py lint \
		$(if $(filter command line,$(origin target)),--target "$(target)",) \
		$(if $(filter command line,$(origin id)),--id "$(id)",) \
		$(if $(filter command line,$(origin lot)),--lot "$(lot)",) \
		$(if $(filter command line,$(origin file)),--file "$(file)",)

batch-plan:
	@if [ -n "$(filter 1 true TRUE yes,$(if $(filter command line,$(origin resume)),$(resume),))" ]; then \
		PYTHONPATH=$(CURDIR) $(PYTHON) tools/batch_scheduler.py resume \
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
			echo "❌ Usage: make batch-plan ids=\"001,002\" [target=<name>] [om_targets=\"002,004|all\"] [runs=\"run1,run2\"] [lot=<N>] [head=1 | after=<lot>] [no_start=1] [bg=0|1] [inv_model=...] [run_model=...] [model=...] [effort=...] [timeout=<sec>] [idle_timeout=<sec>] | make batch-plan resume=1 [lot=<N|N.M|N,>] [reinv=1] [bg=0|1]"; exit 1; \
		fi; \
		PYTHONPATH=$(CURDIR) $(PYTHON) tools/batch_scheduler.py plan --ids "$(if $(filter command line,$(origin ids)),$(ids),)" \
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

batch-status:
	@PYTHONPATH=$(CURDIR) $(PYTHON) tools/batch_scheduler.py status \
		$(if $(filter command line,$(origin lot)),--lot "$(lot)",$(if $(filter command line,$(origin id)),--lot "$(id)",))

batch-resume:
	@PYTHONPATH=$(CURDIR) $(PYTHON) tools/batch_scheduler.py resume \
		$(if $(filter command line,$(origin lot)),--id "$(lot)",$(if $(filter command line,$(origin id)),--id "$(id)",)) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin reinv)),$(reinv),)),--reinv,) \
		$(if $(filter 0,$(if $(filter command line,$(origin bg)),$(bg),)),--fg,--bg) \
		$(if $(filter command line,$(origin inv_model)),--inv-model "$(inv_model)",) \
		$(if $(filter command line,$(origin run_model)),--run-model "$(run_model)",) \
		$(if $(filter command line,$(origin model)),--model "$(model)",) \
		$(if $(filter command line,$(origin effort)),--effort "$(effort)",) \
		$(if $(filter command line,$(origin timeout)),--timeout "$(timeout)",) \
		$(if $(filter command line,$(origin idle_timeout)),--idle-timeout "$(idle_timeout)",)

batch-stop:
	@PYTHONPATH=$(CURDIR) $(PYTHON) tools/batch_scheduler.py stop \
		$(if $(filter command line,$(origin lot)),--lot "$(lot)",$(if $(filter command line,$(origin id)),--lot "$(id)",))

batch-cancel:
	@TARGET="$(if $(filter command line,$(origin lot)),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -z "$$TARGET" ]; then echo "❌ Usage: make batch-cancel lot=<batch_id|lotN[.M]|N[.M]|N[.M],> (or id=...)"; exit 1; fi; \
	PYTHONPATH=$(CURDIR) $(PYTHON) tools/batch_scheduler.py cancel --id "$$TARGET"

batch-archive:
	@TARGET="$(if $(filter command line,$(origin lot)),$(lot),$(if $(filter command line,$(origin id)),$(id),))"; \
	if [ -z "$$TARGET" ]; then echo "❌ Usage: make batch-archive lot=\"<X[.m]-Y[.n]|94.1,94.2|N[.M],>\" [dry_run=1] (or id=...)"; exit 1; fi; \
	PYTHONPATH=$(CURDIR) $(PYTHON) tools/batch_scheduler.py archive --lot "$$TARGET" \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin dry_run)),$(dry_run),)),--dry-run,)

batch-export-reports:
	@PYTHONPATH=$(CURDIR) $(PYTHON) tools/batch_scheduler.py export-reports \
		$(if $(filter command line,$(origin lot)),--lot "$(lot)",$(if $(filter command line,$(origin id)),--lot "$(id)",)) \
		$(if $(filter command line,$(origin out)),--output "$(out)",$(if $(filter command line,$(origin output)),--output "$(output)",))

batch-agy-clean:
	@PYTHONPATH=$(CURDIR) $(PYTHON) tools/batch_scheduler.py agy-clean \
		$(if $(filter command line,$(origin keep_recent)),--keep-recent "$(keep_recent)",) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin compact)),$(compact),)),--compact,) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin dry_run)),$(dry_run),)),--dry-run,) \
		$(if $(filter 1 true TRUE yes,$(if $(filter command line,$(origin prune_orphans)),$(prune_orphans),)),--prune-orphan-brains,) \
		$(if $(filter command line,$(origin min_age_hours)),--min-age-hours "$(min_age_hours)",)
