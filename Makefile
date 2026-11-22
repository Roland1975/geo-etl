# Makefile
# VERSION ID: 36

tree ?= 0
DEFAULT_AGY_INV_MODEL ?= gemini-4-neon-high
DEFAULT_AGY_RUN_MODEL ?= gemini-4-neon-medium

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

include makefiles/01_pipeline_devex.mk
include makefiles/02_datalake_valhalla.mk
include makefiles/03_qa_release.mk
