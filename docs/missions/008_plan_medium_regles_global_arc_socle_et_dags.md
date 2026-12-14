# docs/missions/008_plan_medium_regles_global_arc_socle_et_dags.md
# Mission 008 [READ_ONLY_PLAN] — Audit des Règles Architecturales Socle, Exécution & Multi-DAG (`GLOBAL-ARC` 1/2)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer exhaustivement les `26` spécifications du socle d'exécution, géométrie, contrats Parquet, scale-up et Multi-DAG (`docs/ssot/yaml/specs/global_arc/*.yaml` : `GLOBAL-ARC-1`, `10`, `11`, `12`, `14`, `15`, `20`, `22`, `23`, `29`, `33`, `34`, `36`, `37`, `38`, `39`, `40`, `42`, `43`, `44`, `45`, `48`, `49`, `50`, `51`, `52`) face au code de production, aux gardes pré-vol et à `tests/global_arc/{anti_deadlock,anti_oom,empty_parquet,fail_fast,geometry,scale_up}/`.
- **Socle Multi-DAG vérifié** : `4` DAGs / `29` étapes actives (`7` `iso` dans `config/ini/global_dags.ini`, `9` `infra` `00/05/10/20/30/40/45/50/55` dans `config/ini/infra_dag.ini`, `9` `overture` `00/10/20/30/40/48/50/58/60` dans `config/ini/overture_dag.ini`, `4` `exports` `10/20/30/40` dans `config/ini/exports_dag.ini`), `29` contrats Parquet, gardes pré-vol `core/utils/dag/overture_v3_guard.py`, `core/utils/dag/infra_pillars_guard.py`, `core/utils/dag/exports_preflight_guard.py`, `core/utils/dag/pin_resolver.py`, et double garde WKB O(1) (`[GLOBAL-ARC-43]`, `[GLOBAL-ARC-50]`).
- **Frontières explicites** : Distinct de `009_plan_medium_regles_global_arc_ssot_et_gouvernance.md` (`13` specs SSOT/gouvernance), de `010_plan_medium_regles_reg_overture_et_entites.md`..`012_plan_medium_regles_reg_exports_commerciaux.md` (`REG-*`), de `013_plan_medium_regles_tool.md` (`TOOL-*`) et de `014_plan_high_resilience_memoire_duckdb_et_concurrence.md`.

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make audit-workspace && make audit-parquet-meta && make audit-parquet-meta dag=exports && make sql-probe stage=all`.
- **Seuils effectifs `0 NEAR` (`< 85%` de `[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=297L`, `SQL<=101L`, `TOOL<=212L`, `TEST<=212L`, `INI<=118L`, `YAML_SPEC<=38L`, `conftest<=50L`.
- **Critère d'arrêt fermé & report des cotes** : Croiser les `26` specs listées dans `docs/ssot/yaml/specs/global_arc/*.yaml`, `tmp/repo_tree.txt` et `tests/global_arc/**`, et n'ouvrir un fichier source que sur écart `perimeters`/`test_binding`, alerte CLI ou garde pré-vol ciblé ; reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict de `TAG_DRIVEN_TRACEABILITY`, `[GLOBAL-ARC-28]` et des plafonds fractals `0 NEAR` (`config/ini/global_dags.ini`).
- **Livrable `AUTO_PLAN_MANIFEST` & checklist anti-pièges** : Persister la matrice de conformité des `26` specs dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` conforme à `auto_spawn_read_only_contract` (`meta_prompt.yaml`) : `<= 12` fichiers hors `docs/` par sous-lot `WRITE_COMMIT`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, mention *"édition iso-lignes"* si `NL >= 80% MAXL`, `requires_etl_replay: true` strict (même sur `tools/`/`docs/`), `4` jetons `validation_cmd` (`make iso-activate`, `make etl`, `make capsule-inspect`, `compare=`), `0` directive lecture seule dans le bloc YAML et `0` chevron hors whitelist CLI (utiliser `{stage}`, `{slug}`).
- **Règle modèles enfants** : Déclarer `inv_model: "gemini-4-neon-high"` et `run_model: "gemini-4-neon-medium"` dans le manifeste si un sous-lot touche `core/sql/` ou un mixin `core/` à marge `< 10 L`.

## Pistes d'Exploration
1. **Confinement DuckDB, Géométrie `OGC:CRS84`/`EPSG:3035` & Contrats Parquet (`[GLOBAL-ARC-1]`, `[GLOBAL-ARC-10]`..`[GLOBAL-ARC-23]`, `[GLOBAL-ARC-29]`, `[GLOBAL-ARC-33]`, `[GLOBAL-ARC-34]`, `[GLOBAL-ARC-36]`..`[GLOBAL-ARC-40]`)** :
   - Auditer `ConnectionTracker` (`core/engine.py`), le CRS métrique unique `EPSG:3035` (`OGC:CRS84`, `always_xy = true`), l'idempotence des UDFs (`core/udfs/*.py`), la résilience aux tables vides (`[GLOBAL-ARC-14]`, `[GLOBAL-ARC-38]`), la validation Zero-Trust & anti-érosion de types (`[GLOBAL-ARC-36]`, `[GLOBAL-ARC-37]`) et l'absence de SQL en callback ou `gc.collect()` (`[GLOBAL-ARC-39]`, `[GLOBAL-ARC-40]`).
2. **Scale-Up, Z-Order, Macros Bitwise H3 & Anti-Cross-Join (`[GLOBAL-ARC-42]`..`[GLOBAL-ARC-51]`)** :
   - Vérifier l'allocation asymétrique workers `spawn` (`[GLOBAL-ARC-42]`, `[GLOBAL-ARC-48]`), le throttling Parquet ZSTD et la double garde WKB O(1) (`[GLOBAL-ARC-43]`, `[GLOBAL-ARC-50]`, `make audit-parquet-meta` & `make audit-parquet-meta dag=exports`), les vues virtuelles Zero-RAM (`[GLOBAL-ARC-44]`), `0 UNNEST` (`[GLOBAL-ARC-45]`), les macros bitwise H3 (`[GLOBAL-ARC-49]`) et les plans `EXPLAIN` (`[GLOBAL-ARC-51]`, `make sql-probe stage=all`).
3. **Extensibilité Multi-DAG & Gardes Pré-Vol (`[GLOBAL-ARC-52]`)** :
   - Contrôler la bijection `perimeters` / `test_binding` sur les `4` DAGs / `29` étapes, les gardes pré-vol `core/utils/dag/overture_v3_guard.py`, `core/utils/dag/infra_pillars_guard.py`, `core/utils/dag/exports_preflight_guard.py` et `core/utils/dag/pin_resolver.py`, et la discriminance de `tests/global_arc/{anti_deadlock,anti_oom,empty_parquet,fail_fast,geometry,scale_up}/`.

## Validation
- `git status --short && make budget && make audit-workspace && make audit-parquet-meta && make audit-parquet-meta dag=exports && make sql-probe stage=all`
- Vérifier la présence de la matrice de conformité des `26` specs `global_arc/`, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make schema-probe`, `make impact`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
