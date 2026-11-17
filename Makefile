# Makefile
# VERSION ID: 33

tree ?= 0

DOCKER_ENV := $(wildcard /.dockerenv)

ifeq ($(DOCKER_ENV),)
	EXEC_PY := docker exec -it geo-etl python
	EXEC_PY_HEADLESS := docker exec -i geo-etl python
	EXEC_SH := docker exec -it geo-etl bash -c
	COMPOSE := docker compose
	ROOT_DIR := $(PWD)
else
	EXEC_PY := python
	EXEC_PY_HEADLESS := python
	EXEC_SH := bash -c
	COMPOSE := docker compose --project-directory $(HOST_PWD) -f /app/docker-compose.yml
	ROOT_DIR := $(HOST_PWD)
endif

include makefiles/01_pipeline_devex.mk
include makefiles/02_datalake_valhalla.mk
include makefiles/03_qa_release.mk

# ==============================================================================
# NON-INTERACTIVE ANTIGRAVITY CLI (AGY) TWO-PHASE WORKFLOW (PTY RUNNER)
# ==============================================================================
# Phase 1 (Investigation & OM Drafting in docs/v<VERSION>/prompt_initio.txt):
#   make agy-inv om=om6 draft=tmp/draft_om6.md
#
# Phase 2 (Autonomous In-Place Execution, 4/4 QA Tollgate & Official Smoke-Run):
#   make agy-run om=om6
#
# Execution Rules:
# - Pipeline smoke-runs triggered during Phase 2 always run through the official
#   dispatcher (`make activate aliases="..." toi=uccle_churchill && make etl`)
#   or stage executors (`exec_<stage>.py`).
# - Timestamped PTY logs (including consolidated prompt and /usage start/end):
#   tmp/agy_logs/v<VERSION>_<om>_<inv|run>_<YYYYMMDD_HHMMSS>.log
# ==============================================================================
.PHONY: agy-inv agy-run

agy-inv:
	@if [ -z "$(om)" ] || [ -z "$(draft)" ]; then \
		echo "❌ Usage: make agy-inv om=<om_slug> draft=<path_to_draft>"; exit 1; \
	fi
	@python3 tools/agy_run.py inv --om "$(om)" --draft-file "$(draft)"

agy-run:
	@if [ -z "$(om)" ]; then \
		echo "❌ Usage: make agy-run om=<om_slug>"; exit 1; \
	fi
	@python3 tools/agy_run.py run --om "$(om)"
