# docs/missions/015_plan_medium_suite_tests_couverture_et_rapidite.md
# Mission 015 [READ_ONLY_PLAN] — Audit de la Suite `pytest`, Hermétisme, Anti-Blind Mocks & Vélocité
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer les `238` fichiers `test_*.py` (`245` cas `pytest`) (`tests/{global_arc,reg,tool}/**`) sous quatre angles — hermétisme & indépendance d'ordre, conformité Anti-Blind Mocks & fractales, discriminance des assertions et vélocité d'exécution — afin de planifier des lots atomiques de durcissement et d'accélération.
- **Couverture Multi-DAG, Exports & DevEx** : Intègre `tests/reg/exports/` (`REG-EXP-01..04`, `tests/reg/exports/test_REG_EXP_04_sandbox_validator_gates.py`), `tests/tool/` (`TOOL-DEVEX-11..16`, `tests/tool/batch_scheduler/test_TOOL_DEVEX_07_monophase_om_read.py`, `tests/tool/batch_scheduler/test_TOOL_DEVEX_16_tier2_self_heal_and_observability.py`), `tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_generic_missions_coherence.py`, `make om-lint` (`tools/om_manager.py`) et le court-circuit `[SKIP QA STAMP]` (`tools/check_qa.py`, `tmp/.check_qa_stamp.json`).
- **Frontières explicites** : Distinct de `001_plan_medium_hygiene_dette_technique_et_fractales.md` (hygiène globale du code de production) et de `008_plan_medium_regles_global_arc_socle_et_dags.md`..`013_plan_medium_regles_tool.md` (alignement normatif des specs YAML).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make om-lint && pytest -p no:sugar -q --durations=15 tests/`.
- **Seuils effectifs `0 NEAR` (`< 85%` de `[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=297L`, `SQL<=101L`, `TOOL<=212L`, `TEST<=212L`, `INI<=118L`, `YAML_SPEC<=38L`, `conftest<=50L`.
- **Critère d'arrêt fermé & report des cotes** : N'ouvrir un fichier de test que s'il figure dans le top `15` `--durations=15`, approche `TEST<=212L` / `conftest<=50L` ou présente une faille d'hermétisme/discriminance ; reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict des plafonds `0 NEAR` (`TEST<=212L`, `conftest<=50L`) et de `[GLOBAL-ARC-28]` (`1` `def test_*`/fichier).
- **Livrable `AUTO_PLAN_MANIFEST` & checklist anti-pièges** : Persister le profilage `--durations=15` et les constats d'isolation dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` conforme à `auto_spawn_read_only_contract` (`meta_prompt.yaml`) : `<= 12` fichiers hors `docs/` par sous-lot `WRITE_COMMIT`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, mention *"édition iso-lignes"* si `NL >= 80% MAXL`, `requires_etl_replay: true` strict (même sur `tools/`/`docs/`), `4` jetons `validation_cmd` (`make iso-activate`, `make etl`, `make capsule-inspect`, `compare=`), `0` directive lecture seule dans le bloc YAML et `0` chevron hors whitelist CLI (utiliser `{stage}`, `{slug}`).

## Pistes d'Exploration
1. **Hermétisme & Indépendance d'Ordre (`[GLOBAL-ARC-28]`)** :
   - Vérifier l'usage exclusif de `tmp_path`, l'isolation batch (`GEO_ETL_BATCH_ROOT`, `_isolated_batch_env` dans `tests/tool/batch_scheduler/mixin_batch_scheduler.py`, garde-fou `collect_unisolated_batch_make_calls`), la réinitialisation télémétrie (`reset_telemetry_singletons` dans `tests/base_test.py`) et l'absence de tout appel réseau réel ou écriture dans `data/`, `config/`, `override/` ou `tmp/`.
2. **Anti-Blind Mocks, Garde-Fous Exports/DevEx & Architecture Fractale (`[GLOBAL-ARC-28]`, `[GLOBAL-ARC-30]`, `[GLOBAL-ARC-31]`, `[REG-EXP-04]`, `[TOOL-DEVEX-16]`)** :
   - Contrôler l'absence de `CREATE TABLE` / `COPY` SQL brut dans `tests/**/*.py`, la règle stricte d'`1` `def test_*` par fichier, la liaison `test_binding` sur les `90` specs et les plafonds `TEST<=212L` / `conftest<=50L`.
   - Auditer la robustesse des tests de gouvernance : `tests/reg/exports/test_REG_EXP_04_sandbox_validator_gates.py`, `tests/tool/batch_scheduler/test_TOOL_DEVEX_07_monophase_om_read.py`, `tests/tool/batch_scheduler/test_TOOL_DEVEX_16_tier2_self_heal_and_observability.py`, `tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_generic_missions_coherence.py` et `make om-lint`.
3. **Discriminance, Vélocité & Court-Circuit `[SKIP QA STAMP]` (`[GLOBAL-ARC-10]`, `[GLOBAL-ARC-50]`, `[TOOL-DEVEX-01]`)** :
   - Vérifier la discriminance des assertions (CRS métrique unique `EPSG:3035`, `OGC:CRS84`, tris Z-Order, exceptions taguées), profiler les `15` tests les plus lents via `pytest -p no:sugar -q --durations=15 tests/`, et contrôler l'efficacité du ciblage `make check-fast` et du cache atomique `[SKIP QA STAMP]` (`tools/check_qa.py`, `tmp/.check_qa_stamp.json`).

## Validation
- `git status --short && make budget && make om-lint && pytest -p no:sugar -q --durations=15 tests/`
- Vérifier la présence du profilage `--durations=15`, des constats d'isolation, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make budget`, profilage `pytest --durations=15`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
