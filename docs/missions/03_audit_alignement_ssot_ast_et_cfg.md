# docs/missions/03_audit_alignement_ssot_ast_et_cfg.md
# VERSION ID: 01
# Demande Récurrente 03 — Audit de Correspondance 7 Couches SSOT, Référentiels CSV/INI & Enrichissement AST (`tmp/repo_tree.txt`)

## Contexte & Objectif
Garantir un alignement bidirectionnel strict entre les **7 couches SSOT** (`[GLOBAL-ARC-30]`) — 1) Spécifications `docs/v${VERSION}/yaml/specs/**/*.yaml`, 2) Pipeline `docs/v${VERSION}/yaml/pipeline/*.yaml`, 3) Contrats `config/contracts/**/*.yaml`, 4) Configurations `config/ini/*.ini`, 5) Référentiels `config/csv/*_cfg.csv`, 6) Code de production (`core/`, `executors/`, `tools/`) et 7) Suite de tests (`tests/`) — tout en enrichissant la carte symbolique AST `tmp/repo_tree.txt` générée par `tools/export_codebase.py`.

## Garde-Fous Méthodologiques Obligatoires
- **`[META-BUDGET-PREFLIGHT]`** : Consulter `tmp/repo_tree.txt` en une seule passe et vérifier les marges via `make budget` avant toute édition.
- **`PRIMARY_KEY_ID_NOMENCLATURE`** : Utiliser exclusivement les `stage_id` de `dag.execution_order`.
- **`TAG_DRIVEN_TRACEABILITY`** : Tout tag `[TAG]` présent dans `.py`, `.sql`, `.ini`, `.yaml` ou `.md` doit correspondre exactement à un `id` déclaré dans `docs/v${VERSION}/yaml/specs/**/*.yaml` (ou utiliser le suffixe générique officiel `-X`).

## Périmètre d'Inspection & Actions
1. **Synchronisation Bidirectionnelle INI $\leftrightarrow$ Pipeline YAML $\leftrightarrow$ Code (`[GLOBAL-ARC-30]` / `[GLOBAL-ARC-35]`)** :
   - Vérifier que chaque clé de `config/ini/<stage_id>.ini` (hors `<stage_id>.executor` et `load_*_current_run`) est documentée dans `docs/v${VERSION}/yaml/pipeline/<stage_id>.yaml` (`ini_keys`) et effectivement lue dans le processeur ou l'exécuteur correspondant (zéro clé fantôme, zéro clé orpheline).
   - Vérifier que la topologie `depends_on` et les drapeaux `load_<dep_id>_current_run` dans `config/ini/*.ini` concordent exactement avec `dag.execution_order` dans `config/ini/00_global.ini`.
2. **Synchronisation Contrats Parquet YAML $\leftrightarrow$ Référentiels CSV $\leftrightarrow$ SQL (`[GLOBAL-ARC-36]` / `[REG-VAL-08]`)** :
   - Vérifier l'alignement exact des colonnes et types entre `config/contracts/contract_*.yaml`, `core/parquet_contracts.py` (`ParquetContractValidator`) et les tables créées dans `core/sql/**/*.sql`.
   - Vérifier les bijections inter-CSV dans `config/csv/*_cfg.csv` :
     - bijection 1:1 des `795` `tuple_slug`, `routing_stratum` et `quota_group_slug` entre `routing_tuples_cfg.csv` et `wide_isochrone_tuples_cfg.csv` ;
     - correspondance exacte des `75` `kpi_col_name` de `wide_daas_kpis_cfg.csv` avec `contract_compute_tt_matrix_res12.yaml` ;
     - inclusion stricte des `29` `var_name` de `daas_variables_cfg.csv` dans `contract_build_daas_index_res12.yaml` ;
     - validité de toutes les valeurs `contract_ref` et `code_entrypoint` déclarées dans les 13 fichiers `config/csv/*_cfg.csv`.
3. **Alignement Spécifications YAML $\leftrightarrow$ `perimeters` $\leftrightarrow$ `test_binding`** :
   - Croiser `tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_perimeters_sync.py` et `test_GLOBAL_ARC_30_test_binding_sync.py` avec `docs/v${VERSION}/yaml/specs/**/*.yaml` pour vérifier que chaque `perimeters`, `implementation` et `test_binding` reflète l'état exact du dépôt.
4. **Richesse Sémantique de la Carte AST (`tools/export_codebase.py` & `mixin_tree_walker.py` $\to$ `tmp/repo_tree.txt`)** :
   - Inspecter `tmp/repo_tree.txt` pour identifier tout fichier (`.py`, `.sql`, `.yaml`, `.ini`, `.csv`, `.md`) dont le résumé AST (`[NL/MAXL | def=N/MAX]`, `tags=[...]`, `creates=[...]`, `params=[...]`, `contracts=[...]`, `stage_id`, `spec_id`, signatures typées `def`) est manquant ou incomplet.
   - Enrichir les docstrings/commentaires d'en-tête des fichiers concernés ou affiner `ExportTreeWalkerMixin.summarize_repo_file_ast()` (`tools/mixins/export_codebase/mixin_tree_walker.py`) afin qu'une lecture unique de `tmp/repo_tree.txt` dispense de tout `grep` exploratoire.

## Tollgate de Validation & Livrable
1. Exécuter `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`, zéro `[REPO TREE DRIFT]`).
2. Rédiger le rapport complet dans `tmp/audit_report_<om_slug>.md`.
