# docs/missions/003_fix_alignement_ssot_ast_et_cfg.md
# Mission 003 [READ_ONLY_PLAN] — Alignement Bidirectionnel des 7 Couches SSOT, Contrats CSV & Carte AST
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make schema-probe`, `make impact`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->

## Intention & Périmètre Dédié
- **Finalité** : Détecter toute dérive silencieuse entre les 7 couches SSOT (specs normatives, contrats Parquet, référentiels CSV/INI, code exécutable, tests et carte symbolique AST `tmp/repo_tree.txt`) afin de planifier leur réalignement bidirectionnel strict.
- **Frontières explicites** : Distinct de `001_fix_hygiene_dette_technique_et_fractales.md` (hygiène code mort, dette technique et relief fractal) et de `004_audit_ssot_angles_morts_et_regles.md` (critique du corpus normatif et conception de nouveaux garde-fous).

## Axes d'Exploration Dynamiques (SSOT)
1. **Bijection INI / Pipeline YAML / Contrats Parquet (`[GLOBAL-ARC-30]`, `[GLOBAL-ARC-36]`, `[GLOBAL-ARC-52]`)** :
   - Résoudre dynamiquement l'ensemble des DAGs enregistrés (`config/ini/global_dags.ini`, `config/ini/*_dag.ini`, `config/ini/*.ini`) et contrôler la bijection exacte avec `docs/v${VERSION}/yaml/pipeline/*.yaml`, le graphe `depends_on` / `load_<dep_id>_current_run` et le code exécutable (zéro clé INI fantôme ou orpheline, zéro clé `toi_*` statique, convention `<stem>_csv`).
   - Vérifier la parité de schéma et de typage entre `config/contracts/*.yaml`, `core/parquet_contracts.py` et `core/sql/**/*.sql`.
2. **Souveraineté Relationnelle des Référentiels `config/csv/*_cfg.csv`** :
   - Auditer dynamiquement tous les fichiers `config/csv/*_cfg.csv` : présence obligatoire de la colonne `enabled`, usage exclusif des sentinelles canoniques (`NONE`, `*`, `INHERIT`, `ALL_DAY`), fermeture du graphe FK inter-CSV (`routing_stratum`, `tuple_slug`, `quota_group_slug`, `kpi_col_name`, `var_name`, `contract_ref`, `code_entrypoint`) et cohérence d'empreinte multi-pays via `make check-footprint`.
   - Traquer toute colonne CSV morte (non consommée dans `core/` ou `executors/`), tout repli silencieux (`.get(..., default)`, `COALESCE` masquant une absence) et toute règle métier codée en dur contournant les CSV.
3. **Complétude `perimeters` / `test_binding` & Fidélité de `tmp/repo_tree.txt` (`[TOOL-DEVEX-04]`)** :
   - Croiser `docs/v${VERSION}/yaml/specs/**/*.yaml` (`perimeters`, `test_binding`) avec le code et `tests/**`.
   - Contrôler que `tools/export_codebase.py` et ses mixins exposent sans angle mort les métadonnées structurelles de chaque fichier suivi dans `tmp/repo_tree.txt`.

## Règles de Découpage & Livrable
- **Mode strict `READ_ONLY_PLAN`** (`[TOOL-DEVEX-07]`) : `0` mutation Git, `0` exécution `make etl`, respect de `PRIMARY_KEY_ID_NOMENCLATURE` et des plafonds fractals de `config/ini/global_dags.ini` (`[fractal_limits]`).
- **Rapport & Manifeste** : Persister la matrice d'écarts 7 couches dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).
