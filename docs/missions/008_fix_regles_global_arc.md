# docs/missions/008_fix_regles_global_arc.md
# Mission 008 [READ_ONLY_PLAN] — Audit des Règles Architecturales (`GLOBAL-ARC`, `GLOBAL-CFG`, `GLOBAL-DEF`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make schema-probe`, `make impact`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->

## Intention & Périmètre Dédié
- **Finalité** : Auditer exhaustivement le socle normatif architectural (`docs/v${VERSION}/yaml/specs/global_arc/*.yaml` : `GLOBAL-ARC-*`, `GLOBAL-CFG-*`, `GLOBAL-DEF-*`) face au code de production/outillage, aux auditeurs AST et à la suite `tests/global_arc/**` afin de planifier toute correction de dérive ou renforcement de verrou.
- **Frontières explicites** : Distinct de `009_fix_regles_reg.md` (spécifications métier `REG-*`), de `010_fix_regles_tool.md` (spécifications outillage `TOOL-*`) et de `004_audit_ssot_angles_morts_et_regles.md` (conception de nouveaux garde-fous transverses).

## Axes d'Exploration Dynamiques (SSOT)
1. **Recensement Dynamique & Bijection `perimeters` / `test_binding`** :
   - Énumérer dynamiquement tous les fichiers YAML de `docs/v${VERSION}/yaml/specs/global_arc/*.yaml` et vérifier pour chaque spécification l'alignement exact avec le code réel, les `perimeters` et un `test_binding` réellement discriminant dans `tests/global_arc/**` (zéro test tautologique).
2. **Vérification des Invariants Structurels Critiques** :
   - Confinement DuckDB (`ConnectionTracker`), CRS métrique unique `EPSG:3035` (`OGC:CRS84`, `always_xy = true`, `[GLOBAL-ARC-10]`), zéro `UNNEST` sur les étapes plates (`[GLOBAL-ARC-45]`), fail-fast configuration/exceptions (`[GLOBAL-ARC-25]`, `[GLOBAL-ARC-27]`), Anti-Blind Mocks (`[GLOBAL-ARC-28]`), souveraineté CSV (`[GLOBAL-ARC-30]`), socle préparé `infra_prepared_v1` (`[GLOBAL-ARC-32]`) et CLI `stages=` (`[GLOBAL-ARC-35]`).
3. **Scale-Up & Gouvernance Multi-DAG (`[GLOBAL-ARC-42]`..`[GLOBAL-ARC-51]`, `[GLOBAL-ARC-52]`)** :
   - Vérifier les verrous AST (`tools/mixins/audit_workspace/*.py`) et tests couvrant l'allocation asymétrique workers `spawn`, le throttling Parquet ZSTD, les vues virtuelles Zero-RAM, les macros bitwise H3, le tri Z-Order, le garde-fou anti-Cross-Join et l'extensibilité *N*-DAG.

## Règles de Découpage & Livrable
- **Mode strict `READ_ONLY_PLAN`** (`[TOOL-DEVEX-07]`) : `0` mutation Git, `0` exécution `make etl`, respect de `TAG_DRIVEN_TRACEABILITY`, `[GLOBAL-ARC-28]` et des plafonds fractals de `config/ini/global_dags.ini` (`[fractal_limits]`).
- **Rapport & Manifeste** : Persister la matrice de conformité `global_arc/` dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).
