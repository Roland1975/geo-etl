# docs/missions/008_plan_high_regles_global_arc.md
# Mission 008 [READ_ONLY_PLAN] — Audit des Règles Architecturales (`GLOBAL-ARC`, `GLOBAL-CFG`, `GLOBAL-DEF`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer exhaustivement les `39` specs du socle architectural (`docs/ssot/yaml/specs/global_arc/*.yaml` : `GLOBAL-ARC-*`, `GLOBAL-CFG-*`, `GLOBAL-DEF-*`) face au code de production/outillage, aux auditeurs AST et à la suite `tests/global_arc/**` afin de planifier toute correction de dérive ou renforcement de verrou.
- **Socle Multi-DAG vérifié** : `4` DAGs / `29` étapes actives (`7` `iso` dans `config/ini/global_dags.ini`, `9` `infra` `00/05/10/20/30/40/45/50/55` dans `config/ini/infra_dag.ini`, `9` `overture` `00/10/20/30/40/48/50/58/60` dans `config/ini/overture_dag.ini`, `4` `exports` `10/20/30/40` dans `config/ini/exports_dag.ini`), `28` CSV SSOT, `29` contrats Parquet, `6` modules `makefiles/*.mk` et `90` specs (`REG-EXP-01..04`, `TOOL-DEVEX-12..16`), gardes pré-vol `core/utils/dag/overture_v3_guard.py`, `core/utils/dag/infra_pillars_guard.py`, `core/utils/dag/exports_preflight_guard.py`, `core/utils/dag/pin_resolver.py`, et double garde WKB O(1) (`[GLOBAL-ARC-43]`, `[GLOBAL-ARC-50]`).
- **Frontières explicites** : Distinct de `009_plan_high_regles_reg.md` (spécifications métier `REG-*`), de `010_plan_medium_regles_tool.md` (spécifications outillage `TOOL-*`) et de `004_plan_high_ssot_angles_morts_et_regles.md` (conception de nouveaux garde-fous transverses).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make audit-workspace && make audit-parquet-meta && make audit-parquet-meta dag=exports && make audit-dead-refs exclude_tests_only=1`.
- **Seuils effectifs `0 NEAR` (`< 85%` de `[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=297L`, `SQL<=101L`, `TOOL<=212L`, `TEST<=212L`, `INI<=118L`, `YAML_SPEC<=38L`, `conftest<=50L`.
- **Critère d'arrêt fermé & report des cotes** : Croiser les `39` specs `docs/ssot/yaml/specs/global_arc/*.yaml`, `tmp/repo_tree.txt` et `tests/global_arc/**`, et n'ouvrir un fichier source que sur écart `perimeters`/`test_binding`, alerte CLI ou garde pré-vol ciblé ; reporter les cotes exactes `[NL/MAXL | def=N/MAX]` dans `prompt_initio.txt` pour éviter toute relecture de `tmp/repo_tree.txt` en phase `run_plan`.

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict de `TAG_DRIVEN_TRACEABILITY`, `[GLOBAL-ARC-28]` et des plafonds fractals `0 NEAR` (`config/ini/global_dags.ini`).
- **Livrable `AUTO_PLAN_MANIFEST` & checklist anti-pièges** : Persister la matrice de conformité `global_arc/` dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` conforme à `auto_spawn_read_only_contract` (`meta_prompt.yaml`) : `<= 12` fichiers hors `docs/` par sous-lot `WRITE_COMMIT`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, mention *"édition iso-lignes"* si `NL >= 80% MAXL`, `requires_etl_replay: true` strict (même sur `tools/`/`docs/`), `4` jetons `validation_cmd` (`make iso-activate`, `make etl`, `make capsule-inspect`, `compare=`), `0` directive lecture seule dans le bloc YAML et `0` chevron hors whitelist CLI (utiliser `{stage}`, `{slug}`).
- **Règle modèles enfants** : Déclarer `inv_model: "gemini-4-neon-high"` et `run_model: "gemini-4-neon-medium"` dans le manifeste si un sous-lot touche `core/sql/` ou un mixin `core/` à marge `< 10 L`.

## Pistes d'Exploration
1. **Recensement Dynamique & Bijection `perimeters` / `test_binding` (`[GLOBAL-ARC-30]`)** :
   - Énumérer les `39` specs de `docs/ssot/yaml/specs/global_arc/*.yaml` et vérifier pour chacune l'alignement exact avec les `4` DAGs / `29` étapes (`config/ini/global_dags.ini`, `config/ini/infra_dag.ini`, `config/ini/overture_dag.ini`, `config/ini/exports_dag.ini`), les `perimeters` et un `test_binding` discriminant dans `tests/global_arc/**` (zéro test tautologique).
2. **Invariants Structurels, Gardes Pré-Vol Multi-DAG & Double Garde WKB (`[GLOBAL-ARC-10]`, `[GLOBAL-ARC-14]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-50]`)** :
   - Auditer le confinement DuckDB (`ConnectionTracker`), le CRS métrique unique `EPSG:3035` (`OGC:CRS84`, `always_xy = true`), zéro `UNNEST` sur les étapes plates (`[GLOBAL-ARC-45]`), le Fail-Fast configuration/exceptions (`[GLOBAL-ARC-25]`, `[GLOBAL-ARC-27]`), les Anti-Blind Mocks (`[GLOBAL-ARC-28]`), la souveraineté des `28` CSV SSOT (`[GLOBAL-ARC-30]`), le socle préparé `infra_prepared_v1` (`[GLOBAL-ARC-32]`) et la CLI `stages=` (`[GLOBAL-ARC-35]`).
   - Contrôler les gardes pré-vol `core/utils/dag/overture_v3_guard.py`, `core/utils/dag/infra_pillars_guard.py`, `core/utils/dag/exports_preflight_guard.py` et `core/utils/dag/pin_resolver.py`, ainsi que la double garde WKB O(1) (`QGIS_WKB_REQUIRED` vs `SCALAR_WKB_FORBIDDEN`) et le tri Z-Order via `make audit-parquet-meta`, `make audit-parquet-meta dag=exports` et `make audit-dead-refs exclude_tests_only=1` (`[TOOL-DEVEX-11]`).
3. **Scale-Up & Gouvernance Multi-DAG (`[GLOBAL-ARC-42]`..`[GLOBAL-ARC-52]`)** :
   - Vérifier les verrous AST (`tools/mixins/audit_workspace/*.py`) et tests couvrant l'allocation asymétrique workers `spawn`, le throttling Parquet ZSTD, les vues virtuelles Zero-RAM, les macros bitwise H3, le tri Z-Order, le garde-fou anti-Cross-Join et l'extensibilité *N*-DAG sur les `4` DAGs / `29` étapes et `6` `makefiles/*.mk`.

## Validation
- `git status --short && make budget && make audit-workspace && make audit-parquet-meta && make audit-parquet-meta dag=exports && make audit-dead-refs exclude_tests_only=1`
- Vérifier la présence de la matrice de conformité `global_arc/`, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make schema-probe`, `make impact`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
