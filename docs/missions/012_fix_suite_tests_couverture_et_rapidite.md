# docs/missions/012_fix_suite_tests_couverture_et_rapidite.md
# Mission 012 [READ_ONLY_PLAN] — Audit de la Suite `pytest`, Hermétisme, Anti-Blind Mocks & Vélocité
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer la suite de tests (`tests/{global_arc,reg,tool}/**`) sous quatre angles — hermétisme & indépendance d'ordre, conformité Anti-Blind Mocks & fractales, discriminance des assertions et vélocité d'exécution — afin de planifier des lots atomiques de durcissement et d'accélération.
- **Périmètre V3 & DevEx** : Intègre les garde-fous `make om-lint` (`tools/om_manager.py`, `tools/mixins/om_manager/mixin_om_linter.py`), la cohérence des missions génériques (`tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_generic_missions_coherence.py`), la couverture `[TOOL-DEVEX-11]` (`tests/tool/devex_cli/test_TOOL_DEVEX_11_v3_diagnostics.py`) et le court-circuit `[SKIP QA STAMP]` (`tools/check_qa.py`, `tmp/.check_qa_stamp.json`).
- **Frontières explicites** : Distinct de `001_fix_hygiene_dette_technique_et_fractales.md` (hygiène globale du code de production) et de `008_fix_regles_global_arc.md` / `009_fix_regles_reg.md` / `010_fix_regles_tool.md` (alignement normatif des specs YAML).

## Faits & Mesures
- **Profilage & durée de suite** : Relever en lecture seule les durées via `pytest -p no:sugar -q --durations=15 tests/`, l'état fractal via `make budget` et la pertinence du ciblage rapide `make check-fast` ainsi que du cache `[SKIP QA STAMP]` (`tools/check_qa.py`, `tmp/.check_qa_stamp.json`).
- **Vérification des garde-fous OM & V3** : Contrôler la couverture de `tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_generic_missions_coherence.py`, `tests/tool/devex_cli/test_TOOL_DEVEX_11_v3_diagnostics.py` et `make om-lint`.

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict des plafonds fractals `TEST` et `tests/conftest.py` résolus depuis `config/ini/global_dags.ini` (`[fractal_limits]`).
- **Livrable `AUTO_PLAN_MANIFEST`** : Persister le profilage `--durations=15` et les constats d'isolation dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques `<= 12` fichiers hors `docs/`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).

## Pistes d'Exploration
1. **Hermétisme & Indépendance d'Ordre (`[GLOBAL-ARC-28]`)** :
   - Vérifier l'usage exclusif de `tmp_path`, l'isolation batch (`GEO_ETL_BATCH_ROOT`, `_isolated_batch_env` dans `tests/tool/batch_scheduler/mixin_batch_scheduler.py`, garde-fou `collect_unisolated_batch_make_calls`), la réinitialisation télémétrie (`reset_telemetry_singletons` dans `tests/base_test.py`) et l'absence de tout appel réseau réel ou écriture dans `data/`, `config/`, `override/` ou `tmp/`.
2. **Anti-Blind Mocks, Garde-Fous OM/V3 & Architecture Fractale (`[GLOBAL-ARC-28]`, `[GLOBAL-ARC-30]`, `[GLOBAL-ARC-31]`, `[TOOL-DEVEX-11]`)** :
   - Contrôler l'absence de `CREATE TABLE` / `COPY` SQL brut dans `tests/**/*.py`, la règle stricte d'`1` `def test_*` par fichier, la liaison `test_binding` et les plafonds `tests/conftest.py` / `TEST` (`config/ini/global_dags.ini`).
   - Auditer la robustesse des tests de gouvernance `make om-lint` (`tools/om_manager.py`, `tools/mixins/om_manager/mixin_om_linter.py`), `tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_generic_missions_coherence.py` et `tests/tool/devex_cli/test_TOOL_DEVEX_11_v3_diagnostics.py`.
3. **Discriminance, Vélocité & Court-Circuit `[SKIP QA STAMP]` (`[GLOBAL-ARC-10]`, `[GLOBAL-ARC-50]`, `[TOOL-DEVEX-01]`)** :
   - Vérifier la discriminance des assertions (CRS métrique unique `EPSG:3035`, tris Z-Order, exceptions taguées), profiler les 15 tests les plus lents via `pytest -p no:sugar -q --durations=15 tests/`, et contrôler l'efficacité du ciblage `make check-fast` et du cache atomique `[SKIP QA STAMP]` (`tools/check_qa.py`, `tmp/.check_qa_stamp.json`).

## Validation
- `git status --short && make budget && pytest -p no:sugar -q --durations=15 tests/`
- Vérifier la présence du profilage `--durations=15`, des constats d'isolation et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make budget`, profilage `pytest --durations=15`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
