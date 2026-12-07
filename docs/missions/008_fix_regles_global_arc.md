# docs/missions/008_fix_regles_global_arc.md
# Mission 008 [READ_ONLY_PLAN] — Audit des Règles Architecturales (`GLOBAL-ARC`, `GLOBAL-CFG`, `GLOBAL-DEF`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer exhaustivement le socle normatif architectural (`docs/ssot/yaml/specs/global_arc/*.yaml` : `GLOBAL-ARC-*`, `GLOBAL-CFG-*`, `GLOBAL-DEF-*`) face au code de production/outillage, aux auditeurs AST et à la suite `tests/global_arc/**` afin de planifier toute correction de dérive ou renforcement de verrou.
- **Topologie Multi-DAG V3 aplatie** : Contrôle ancré sur les `25` étapes actives (`7` `iso` dans `config/ini/global_dags.ini`, `9` `infra` dont `40/45/50/55` dans `config/ini/infra_dag.ini`, `9` `overture` dont `48/50/58/60` dans `config/ini/overture_dag.ini`), les gardes pré-vol `core/utils/dag/overture_v3_guard.py` et `core/utils/dag/infra_pillars_guard.py`, et la double garde WKB O(1) (`[GLOBAL-ARC-43]`, `[GLOBAL-ARC-50]`).
- **Frontières explicites** : Distinct de `009_fix_regles_reg.md` (spécifications métier `REG-*`), de `010_fix_regles_tool.md` (spécifications outillage `TOOL-*`) et de `004_audit_ssot_angles_morts_et_regles.md` (conception de nouveaux garde-fous transverses).

## Faits & Mesures
- **Sondes architecturales & V3 (`[TOOL-DEVEX-11]`)** : Relever en lecture seule les métriques statiques et contractuelles via `make budget`, `make audit-workspace`, `make audit-parquet-meta` (`tools/audit_parquet_meta.py`) et `make audit-dead-refs` (`tools/audit_dead_refs.py`).
- **Bijection `perimeters` / `test_binding`** : Croiser `docs/ssot/yaml/specs/global_arc/*.yaml`, `tmp/repo_tree.txt` (`make tree`) et `tests/global_arc/**` sur les `25` étapes Multi-DAG.

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict de `TAG_DRIVEN_TRACEABILITY`, `[GLOBAL-ARC-28]` et des plafonds fractals résolus depuis `config/ini/global_dags.ini` (`[fractal_limits]`).
- **Livrable `AUTO_PLAN_MANIFEST`** : Persister la matrice de conformité `global_arc/` dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques `<= 12` fichiers hors `docs/`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).

## Pistes d'Exploration
1. **Recensement Dynamique & Bijection `perimeters` / `test_binding` (`[GLOBAL-ARC-30]`)** :
   - Énumérer dynamiquement tous les fichiers YAML de `docs/ssot/yaml/specs/global_arc/*.yaml` et vérifier pour chaque spécification l'alignement exact avec les `25` étapes Multi-DAG (`config/ini/global_dags.ini`, `config/ini/infra_dag.ini`, `config/ini/overture_dag.ini`), les `perimeters` et un `test_binding` réellement discriminant dans `tests/global_arc/**` (zéro test tautologique).
2. **Invariants Structurels, Gardes Pré-Vol V3 & Double Garde WKB (`[GLOBAL-ARC-10]`, `[GLOBAL-ARC-14]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-50]`)** :
   - Auditer le confinement DuckDB (`ConnectionTracker`), le CRS métrique unique `EPSG:3035` (`OGC:CRS84`, `always_xy = true`), zéro `UNNEST` sur les étapes plates (`[GLOBAL-ARC-45]`), le Fail-Fast configuration/exceptions (`[GLOBAL-ARC-25]`, `[GLOBAL-ARC-27]`), les Anti-Blind Mocks (`[GLOBAL-ARC-28]`), la souveraineté CSV (`[GLOBAL-ARC-30]`), le socle préparé `infra_prepared_v1` (`[GLOBAL-ARC-32]`) et la CLI `stages=` (`[GLOBAL-ARC-35]`).
   - Contrôler les gardes pré-vol `core/utils/dag/overture_v3_guard.py` et `core/utils/dag/infra_pillars_guard.py`, ainsi que la double garde WKB O(1) (`QGIS_WKB_REQUIRED` vs `SCALAR_WKB_FORBIDDEN`) et le tri Z-Order via `make audit-parquet-meta` et `make audit-dead-refs` (`[TOOL-DEVEX-11]`).
3. **Scale-Up & Gouvernance Multi-DAG (`[GLOBAL-ARC-42]`..`[GLOBAL-ARC-51]`, `[GLOBAL-ARC-52]`)** :
   - Vérifier les verrous AST (`tools/mixins/audit_workspace/*.py`) et tests couvrant l'allocation asymétrique workers `spawn`, le throttling Parquet ZSTD, les vues virtuelles Zero-RAM, les macros bitwise H3, le tri Z-Order, le garde-fou anti-Cross-Join et l'extensibilité *N*-DAG sur les `25` étapes.

## Validation
- `git status --short && make budget && make audit-workspace && make audit-dead-refs`
- Vérifier la présence de la matrice de conformité `global_arc/` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make schema-probe`, `make impact`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
