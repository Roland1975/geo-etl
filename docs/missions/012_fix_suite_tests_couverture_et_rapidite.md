# docs/missions/012_fix_suite_tests_couverture_et_rapidite.md
# Mission 012 [READ_ONLY_PLAN] — Audit de la Suite `pytest`, Hermétisme, Anti-Blind Mocks & Vélocité
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make budget`, profilage `pytest --durations=15`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->

## Intention & Périmètre Dédié
- **Finalité** : Auditer la suite de tests (`tests/{global_arc,reg,tool}/**`) sous quatre angles — hermétisme & indépendance d'ordre, conformité Anti-Blind Mocks & fractales, discriminance des assertions et vélocité d'exécution — afin de planifier des lots atomiques de durcissement et d'accélération.
- **Frontières explicites** : Distinct de `001_fix_hygiene_dette_technique_et_fractales.md` (hygiène globale du code de production) et de `008_fix_regles_global_arc.md` / `009_fix_regles_reg.md` / `010_fix_regles_tool.md` (alignement normatif des specs YAML).

## Axes d'Exploration Dynamiques (SSOT)
1. **Hermétisme & Indépendance d'Ordre** :
   - Vérifier l'usage exclusif de `tmp_path`, l'isolation batch (`GEO_ETL_BATCH_ROOT`, `_isolated_batch_env` dans `tests/tool/batch_scheduler/mixin_batch_scheduler.py`, garde-fou `collect_unisolated_batch_make_calls`), la réinitialisation télémétrie (`reset_telemetry_singletons` dans `tests/base_test.py`) et l'absence de tout appel réseau réel ou écriture dans `data/`, `config/`, `override/` ou `tmp/`.
2. **Anti-Blind Mocks & Architecture Fractale (`[GLOBAL-ARC-28]`, `[GLOBAL-ARC-30]`, `[GLOBAL-ARC-31]`)** :
   - Contrôler l'absence de `CREATE TABLE` / `COPY` SQL brut dans `tests/**/*.py`, la règle stricte d'`1` `def test_*` par fichier, la liaison `test_binding`, et le respect des plafonds `tests/conftest.py` et `TEST` résolus dynamiquement depuis `config/ini/global_dags.ini` (`[fractal_limits]`).
3. **Discriminance & Vélocité (`[GLOBAL-ARC-10]`, `[GLOBAL-ARC-50]`)** :
   - Vérifier la discriminance des assertions (CRS métrique unique `EPSG:3035`, tris Z-Order, exceptions taguées) et profiler la suite via `pytest -p no:sugar -q --durations=15 tests/` ainsi que la pertinence du ciblage `make check-fast`.

## Règles de Découpage & Livrable
- **Mode strict `READ_ONLY_PLAN`** (`[TOOL-DEVEX-07]`) : `0` mutation Git, `0` exécution `make etl`, respect strict des plafonds fractals `TEST` et `conftest.py` résolus depuis `config/ini/global_dags.ini`.
- **Rapport & Manifeste** : Persister le profilage `--durations=15` et les constats d'isolation dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).
