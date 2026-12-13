# Makefile

.DEFAULT_GOAL := help

tree ?= 0
DEFAULT_AGY_INV_MODEL ?= gemini-4-neon-high
DEFAULT_AGY_RUN_MODEL ?= gemini-4-neon-medium
ifdef GEO_ETL_BATCH_ROOT
export GEO_ETL_BATCH_ROOT
endif
ifdef GEO_ETL_IGNORE_LIVE_WORKER
export GEO_ETL_IGNORE_LIVE_WORKER
endif

DOCKER_ENV := $(wildcard /.dockerenv)

ifeq ($(DOCKER_ENV),)
	DOCKER_TTY := $(shell [ -t 0 ] && echo "-it" || echo "-i")
	EXEC_PY := docker exec $(DOCKER_TTY) geo-etl python
	EXEC_PY_HEADLESS := docker exec -i geo-etl python
	EXEC_SH := docker exec $(DOCKER_TTY) geo-etl bash -c
	COMPOSE := docker compose
	ROOT_DIR := $(PWD)
else
	EXEC_PY := python
	EXEC_PY_HEADLESS := python
	EXEC_SH := bash -c
	COMPOSE := docker compose --project-directory $(HOST_PWD) -f /app/docker-compose.yml
	ROOT_DIR := $(HOST_PWD)
endif

include makefiles/00_helpers.mk
include makefiles/01_dag_overture.mk
include makefiles/02_dag_infra.mk
include makefiles/03_dag_iso.mk
include makefiles/04_dag_exports.mk
include makefiles/05_batch.mk
