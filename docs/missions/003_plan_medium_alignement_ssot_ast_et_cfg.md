# docs/missions/003_plan_medium_alignement_ssot_ast_et_cfg.md
# Mission 003 [READ_ONLY_PLAN] — Alignement Bidirectionnel des 7 Couches SSOT, Contrats CSV & Carte AST
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Détecter toute dérive silencieuse entre les `7` couches SSOT (specs normatives, contrats Parquet `overture_v3`, `infra_v3` & `exports`, référentiels CSV/INI, code exécutable, tests et carte symbolique AST `tmp/repo_tree.txt`) afin de planifier leur réalignement bidirectionnel strict.
- **Périmètre Multi-DAG vérifié** : Bijection complète sur `4` DAGs / `29` étapes (`7` `iso` dans `config/ini/global_dags.ini`, `9` `infra` `40/45/50/55` dans `config/ini/infra_dag.ini`, `9` `overture` `48/50/58/60` dans `config/ini/overture_dag.ini`, `4` `exports` `10/20/30/40` dans `config/ini/exports_dag.ini`), `28` CSV SSOT (incluant `config/csv/commercial_territories_cfg.csv`, `config/csv/commercial_portal_routing_cfg.csv`, `config/csv/commercial_columns_cfg.csv` et `core/utils/config/exports_catalog_loader.py`), `29` contrats Parquet (incluant `config/contracts/contract_exp_commercial_packs.yaml`), `config/audit_rules.yaml`, `config/agent_harness_contract.yaml`, `6` `makefiles/*.mk` et `91` specs (`REG-EXP-01..04`, `TOOL-DEVEX-12..17`).
- **Frontières explicites** : Distinct de `001_plan_medium_hygiene_dette_technique_et_fractales.md` (hygiène code mort, dette technique et relief fractal) et de `004_plan_high_ssot_angles_morts_et_regles.md` (critique du corpus normatif et conception de nouveaux garde-fous).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make check-footprint && make audit-workspace && make audit-dead-refs exclude_tests_only=1 && make audit-parquet-meta overture=active`.
- **Seuils bloquants `0 OVER` (`[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=350L`, `SQL<=120L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L` (`NEAR >= 85%` en vigie informative) ; inventaire confronté à `tmp/repo_tree.txt` (`make tree`), `config/contracts/**/*.yaml`, `config/audit_rules.yaml`, `config/agent_harness_contract.yaml`, `docs/ssot/yaml/pipeline/*.yaml` (`31` fichiers) et `docs/ssot/yaml/specs/**/*.yaml` (`91` specs).
- **Critère d'arrêt fermé & report des cotes** : N'ouvrir que les fichiers en écart sur une des `7` couches ou signalés par les sondes ci-dessus ; reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect de `PRIMARY_KEY_ID_NOMENCLATURE` et des plafonds fractals `0 OVER` (`NEAR >= 85%` informatif).
- **Livrable** : la matrice d'écarts `7` couches dans `${STEP_DIR}/final_report.md` (SSOT `auto_spawn_read_only_contract` : `config/agent_harness_contract.yaml`, `meta_prompt.yaml`, `docs/prompts/inv_plan.txt`).

## Pistes d'Exploration
1. **Bijection INI / Pipeline YAML / Contrats Parquet (`[GLOBAL-ARC-30]`, `[GLOBAL-ARC-36]`, `[GLOBAL-ARC-52]`, `[REG-EXP-01]`, `[TOOL-DEVEX-11]`)** :
   - Résoudre dynamiquement les `4` DAGs / `29` étapes enregistrées (`config/ini/global_dags.ini`, `config/ini/infra_dag.ini`, `config/ini/overture_dag.ini`, `config/ini/exports_dag.ini`, `config/ini/*.ini`) et contrôler la bijection exacte avec `docs/ssot/yaml/pipeline/*.yaml`, le graphe `depends_on` / `load_<stage_id>_current_run` et le code exécutable (zéro clé INI fantôme ou orpheline, zéro clé `toi_*` statique, convention `*_csv`, zéro Run ID horodaté figé dans `config/ini/*.ini` sous contrainte `HANDS_OFF_INI` via `collect_ini_hygiene_issues()` et `parent_iso_run = pin:baseline_benelux_fr_de`).
   - Vérifier la parité de schéma, typage strict (`INT32`/`INT64` public `REG-EXP-01..04`) et méta-contrats `overture_v3` / `infra_v3` / `exports` entre `config/contracts/**/*.yaml` (`29` contrats dont `config/contracts/contract_exp_commercial_packs.yaml`), `core/parquet_contracts.py`, `core/sql/**/*.sql` et les sondes `make audit-dead-refs` / `make audit-parquet-meta`.
2. **Souveraineté Relationnelle des `28` Référentiels `config/csv/*_cfg.csv`** :
   - Auditer dynamiquement les `28` CSV SSOT (incluant `config/csv/commercial_territories_cfg.csv`, `config/csv/commercial_portal_routing_cfg.csv`, `config/csv/commercial_columns_cfg.csv` et leur chargeur Fail-Fast `core/utils/config/exports_catalog_loader.py`) : colonne `enabled`, sentinelles canoniques (`NONE`, `*`, `INHERIT`, `ALL_DAY`), fermeture FK inter-CSV (`routing_stratum`, `tuple_slug`, `quota_group_slug`, `kpi_col_name`, `var_name`, `contract_ref`, `code_entrypoint`) et cohérence multi-pays via `make check-footprint`.
   - Traquer toute colonne CSV morte (non consommée dans `core/` ou `executors/`), tout repli silencieux (`.get(..., default)`, `COALESCE` masquant une absence) et toute règle métier ou portail codée en dur en Python.
3. **Complétude `perimeters` / `test_binding` (`91` Specs) & Fidélité de `tmp/repo_tree.txt` (`[TOOL-DEVEX-04]`)** :
   - Croiser `docs/ssot/yaml/specs/**/*.yaml` (`perimeters`, `test_binding`, incluant `REG-EXP-01..04` et `TOOL-DEVEX-12..17`) avec le code, `config/audit_rules.yaml`, `config/agent_harness_contract.yaml`, `makefiles/*.mk` (`6` modules) et `tests/**`, et vérifier la parité dynamique `meta_prompt.yaml` vs `docker-compose.yml` & `config/ini/*.ini` (`VALHALLA_CONCURRENCY=14`, `mem_limit=20g`, `pillars_memory_limit_gb=44`, `wave=64`, `[engine.profiles].max_memory_global` par DAG ; verrou `tests/tool/batch_scheduler/test_TOOL_DEVEX_17_meta_prompt_ground_truth_parity.py`).
   - Contrôler que `tools/export_codebase.py` et ses mixins exposent sans angle mort les métadonnées structurelles de chaque fichier suivi dans `tmp/repo_tree.txt`.

## Validation
- `git status --short && make budget && make check-footprint && make audit-dead-refs exclude_tests_only=1`
- Vérifier la présence de la matrice d'écarts `7` couches, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make schema-probe`, `make impact`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
