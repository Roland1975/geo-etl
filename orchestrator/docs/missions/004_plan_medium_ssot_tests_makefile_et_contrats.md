# docs/missions/004_plan_medium_ssot_tests_makefile_et_contrats.md
# Mission 004 [READ_ONLY_PLAN] — Synchronisation SSOT, Suites Hermétiques, Makefile & Contrats
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Périmètre** : cadrage Plan-and-Execute 1-à-N pour `target: orchestrator` (`orchestrator/`, `requires_etl_replay: false`, `docker_container: null`, `0` mutation disque hors `final_report.md`).
- **Enjeu d'architecture** : maintenir la parité post-cutover `[ORCH-ARC-01]` / `[ORCH-BATCH-01]` / `[ORCH-AGY-01]` entre la matrice SSOT locale, les `12` suites hermétiques `tests/test_ORCH_*.py`, la gouvernance IA (`AGENTS.md`, `meta_prompt.yaml`), la surface CLI `Makefile` et le contrat déclaratif `config/agent_harness_contract.yaml`.

## Faits & Mesures
- Périmètre audité : `docs/ssot/yaml/specs/{00_document,ORCH_ARC_01,ORCH_BATCH_01,ORCH_AGY_01}.yaml`, `tests/test_ORCH_*.py` (`12` suites hermétiques), `AGENTS.md`, `meta_prompt.yaml`, `Makefile` (`20` cibles : `8` QA, `4` OM, `8` Batch), `config/agent_harness_contract.yaml` (`3` clés racines, garde `test_contract_make_commands_exist_in_target_makefiles`) et `docs/CUTOVER_RUNBOOK.md` (référence historique & rollback post-cutover).
- Sécurité & visibilité synoptique `:ro` : lecture seule autorisée sur les 3 `repo_tree.txt` et `git -C /app status -sb` / `log` (`0` commande Git mutante, `0` accès `~/.aws/*` ni `AWS_*`, `0` mutation AWS/S3).

## Rapports Sources
- N/A

## Objectif & Invariants
- Émettre un manifeste `AUTO_PLAN_MANIFEST` découpant la mise en conformité SSOT, tests, Makefile et contrats en sous-lots `WRITE_COMMIT` atomiques (`target: orchestrator`, `<= 12` fichiers hors `docs/`, `0 OVER`, `requires_etl_replay: false`, `validation_cmd: python3 tools/sync_headers.py --no-tree && make tree && make budget && make check-q`, 1 axe technique par sous-lot, ou `status: NO_OP_CLEAN`).
- Invariants de cadrage : specs YAML `<= 45 L` (`<= 38 L` pour `0 NEAR`) et `<= 24 576 B` en `status: active` en bijection exacte avec les `12` suites hermétiques `tests/test_ORCH_*.py`, `AGENTS.md` `<= 5 500 B`, `meta_prompt.yaml` `<= 135 L` et `<= 5 500 B`, `config/agent_harness_contract.yaml` `<= 10 500 B` à `3` clés racines exactes avec garde multi-cibles `test_contract_make_commands_exist_in_target_makefiles`, `Makefile` à `20` cibles autonomes (`0` snippet inline `python -c`), et préservation sur disque de `docs/CUTOVER_RUNBOOK.md` (référence historique & rollback, `L1` immuable).

## Pistes d'Exploration
- Fichiers candidats : `docs/ssot/yaml/specs/*.yaml`, `tests/test_ORCH_*.py`, `AGENTS.md`, `meta_prompt.yaml`, `Makefile`, `config/agent_harness_contract.yaml`, `docs/CUTOVER_RUNBOOK.md`.
- Commandes lecture seule : `make help`, `make budget`, `make check-q`, `git -C /app status -sb`, lecture des 3 `repo_tree.txt`.

## Validation
- `make help`, `make budget`, `make check-q`, `git -C /app status -sb` et validation structurelle de `AUTO_PLAN_MANIFEST` (`0` mutation disque hors `final_report.md`).
