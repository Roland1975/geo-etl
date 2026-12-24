# docs/missions/004_plan_medium_ssot_tests_makefile_et_cutover.md
# Mission 004 [READ_ONLY_PLAN] — Synchronisation SSOT, Suites Hermétiques, Makefile & Runbook Cutover
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Périmètre** : cadrage Plan-and-Execute 1-à-N pour `target: orchestrator` (`orchestrator/`, `requires_etl_replay: false`, `docker_container: null`, `0` mutation disque hors `final_report.md`).
- **Enjeu d'architecture** : maintenir la synchronisation `[ORCH-ARC-01]` / `[ORCH-BATCH-01]` / `[ORCH-AGY-01]` entre la matrice SSOT locale, les suites hermétiques `tests/test_ORCH_*.py`, la gouvernance IA, la surface CLI `Makefile`, le contrat harnais et le runbook de bascule Strangler Fig.

## Faits & Mesures
- Périmètre audité : `docs/ssot/yaml/specs/{00_document,ORCH_ARC_01,ORCH_BATCH_01,ORCH_AGY_01}.yaml`, `tests/test_ORCH_*.py`, `AGENTS.md`, `meta_prompt.yaml`, `Makefile` (`20` cibles : `8` QA, `4` OM, `8` Batch), `config/agent_harness_contract.yaml` (`3` clés racines) et `docs/CUTOVER_RUNBOOK.md`.
- Sécurité & visibilité synoptique `:ro` : lecture seule autorisée sur les 3 `repo_tree.txt` et `git -C /app status -sb` / `log` (`0` commande Git mutante, `0` accès `~/.aws/*` ni `AWS_*`, `0` mutation AWS/S3).

## Rapports Sources
- N/A

## Objectif & Invariants
- Émettre un manifeste `AUTO_PLAN_MANIFEST` découpant la mise en conformité SSOT, tests, Makefile et runbook de cutover en sous-lots `WRITE_COMMIT` atomiques (`target: orchestrator`, `<= 12` fichiers hors `docs/`, `0 OVER`, `requires_etl_replay: false`, `validation_cmd: python3 tools/sync_headers.py --no-tree && make tree && make budget && make check-q`, 1 axe technique par sous-lot, ou `status: NO_OP_CLEAN`).
- Invariants de cadrage : specs YAML `<= 45 L` et `<= 24 576 B` en `status: active` en bijection exacte avec les suites hermétiques `tests/test_ORCH_*.py`, `AGENTS.md` `<= 8 000 B`, `meta_prompt.yaml` `<= 135 L` et `<= 14 000 B`, `Makefile` à `20` cibles autonomes (`0` snippet inline `python -c`), `config/agent_harness_contract.yaml` à `3` clés racines exactes, et cohérence opérationnelle de `docs/CUTOVER_RUNBOOK.md` (pré-vol `trustedWorkspaces`, bascule Makefiles/worker, verrous QA racine, préservation `(v1.03, b747-lot320.5)` / `latest -> v1.03.01` et rollback).

## Pistes d'Exploration
- Fichiers candidats : `docs/ssot/yaml/specs/*.yaml`, `tests/test_ORCH_*.py`, `AGENTS.md`, `meta_prompt.yaml`, `Makefile`, `config/agent_harness_contract.yaml`, `docs/CUTOVER_RUNBOOK.md`.
- Commandes lecture seule : `make help`, `make budget`, `make check-q`, `git -C /app status -sb`, lecture des 3 `repo_tree.txt`.

## Validation
- `make help`, `make budget`, `make check-q`, `git -C /app status -sb` et validation structurelle de `AUTO_PLAN_MANIFEST` (`0` mutation disque hors `final_report.md`).
