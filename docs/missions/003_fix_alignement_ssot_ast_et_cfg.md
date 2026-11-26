# docs/missions/003_fix_alignement_ssot_ast_et_cfg.md
# Mission 03 [WRITE_COMMIT] — Alignement Bidirectionnel des 7 Couches SSOT, Contrats CSV Stricts & Fidélité de la Carte AST
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: CODE_SPECS_TESTS_AND_REPORT -->

## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection `make capsule-inspect run=<ref_run>` en phase `inv`, correction directe des écarts en phase `run`, puis rejeu iso-périmètre (`make etl-activate stages="0-100" release=<r> dataset=<d> toi=<t> && make etl` + `make capsule-inspect run=<new_run> compare=<ref_run>`, `Delta_Rows = +0`) uniquement si un fichier pipeline (`main.py`, `core/`, `executors/`, `config/ini/`, `config/csv/`) a été modifié (saut ETL autorisé sinon).
<!-- <<< [TARGET_RUNS_END] -->

## Esprit & Problème à Résoudre
Éliminer toute dérive silencieuse entre les spécifications normatives, les contrats de données, les référentiels CSV/INI, le code exécutable, les tests et la carte symbolique AST (`tmp/repo_tree.txt`), afin que le dépôt demeure 100 % auto-porteur et qu'une lecture unique de `tmp/repo_tree.txt` suffise à orienter tout audit.

## Invariants & Critères de Succès
- **Bijection SSOT complète (`[GLOBAL-ARC-30]`)** : Zéro clé INI fantôme ou orpheline face à `docs/v${VERSION}/yaml/pipeline/*.yaml` et au code (incluant `00_global.ini`, `01_global_routing_cube.ini` et `02_crossborder_perimeters.ini`) ; zéro clé `toi_*` statique (SSOT unique `perimeters_toi_cfg.csv`), zéro clé INI legacy purgée (sources Silver via `datalake_base_dir`), convention `<stem>_csv` sur toutes les clés `*_cfg_csv`, et zéro divergence de schéma ou de typage entre `config/contracts/*.yaml`, `core/parquet_contracts.py` et `core/sql/**/*.sql` (`[GLOBAL-ARC-36]`).
- **Intégrité relationnelle & consommation stricte des référentiels `config/csv/*_cfg.csv` (`v1.62` / `OM 121`)** :
  - **26/26 CSV** avec colonne `enabled` obligatoire (`division_levels_cfg.csv` inclus), **`4` sentinelles canoniques** (`NONE`, `*`, `INHERIT`, `ALL_DAY` — bannissant `OFF`, `<DEFAULT>`, `<DEFAULT_NEUTRAL>`, `ALL`, `ANY`), et vérification d'empreinte multi-pays `make check-footprint` (`I1..I9`).
  - Toutes les clés étrangères inter-CSV (`routing_stratum`, `tuple_slug`, `quota_group_slug`, `kpi_col_name`, `var_name`, `contract_ref`, `code_entrypoint`) doivent former un graphe fermé et cohérent avec leurs contrats YAML cibles.
  - **Zéro colonne morte ni valeur par défaut silencieuse** : chaque colonne déclarée dans un fichier `config/csv/*_cfg.csv` doit être explicitement lue, typée et exploitée dans `core/` ou `executors/`, sans repli implicite masquant une absence ou une dérive de schéma (proscrire `row.get("col", default)` ou `COALESCE(col, ...)` sur les colonnes CSV).
  - **Zéro règle métier codée en dur** : aucune règle métier relevant du paramétrage référentiel (listes de catégories/classes Overture, seuils de distance/temps, pondérations, pénalités modales, quotas ou filtres de tuples) ne doit être figée en dur dans `core/` ou `executors/` en contournant `config/csv/*_cfg.csv`.
- **Complétude `perimeters` / `test_binding` & Carte AST** : Chaque spécification `docs/v${VERSION}/yaml/specs/**/*.yaml` reflète fidèlement son périmètre réel, et `tmp/repo_tree.txt` expose sans angle mort les métadonnées structurelles de chaque fichier du dépôt.

## Pistes d'Exploration (phase `inv`)
- Croiser dynamiquement les 7 couches SSOT sans présupposer de compteurs figés afin de débusquer les clés non référencées, les `perimeters` incomplets ou les fichiers sous-documentés dans `tmp/repo_tree.txt` (via `tools/export_codebase.py` et ses mixins).
- Auditer systématiquement chaque `config/csv/*_cfg.csv` en bijection avec ses lecteurs Python/SQL (`core/`, `executors/`) : lister toute colonne CSV non consommée, tout accès avec valeur par défaut (`.get(..., default)`, `COALESCE`), et réciproquement repérer dans le code les constantes/listes métier littérales à rapatrier dans les CSV.
- Vérifier la cohérence du graphe multi-DAG sur les `28` étapes (`config/ini/00_global.ini`, `00_infra_dag.ini`, `00_overture_dag.ini`) et des graphes `depends_on` / `load_<dep_id>_current_run` dans les fichiers `config/ini/<stage_id>.ini`.

## Contraintes Non-Négociables & Tollgate
- **`[META-BUDGET-PREFLIGHT]` & `PRIMARY_KEY_ID_NOMENCLATURE`** : Désigner les étapes exclusivement par leur `stage_id` ; respecter tous les plafonds fractals hors zone `NEAR` (`Total OVER: 0 | NEAR >= 85%: 0`).
- **Validation** : `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, zéro `[REPO TREE DRIFT]`), rejeu iso-périmètre conditionnel (`make etl-activate stages="0-100" release=<r> dataset=<d> toi=<t> && make etl` + `make capsule-inspect run=<new_run> compare=<ref_run>`, `Delta_Rows = +0`) si le code pipeline est modifié, puis rapport complet dans `${STEP_DIR}/final_report.md`.
- **`MODE: WRITE_COMMIT` (Diagnostic & Remédiation Directe)** : Corriger directement dans le dépôt les écarts détectés (code, specs YAML, tests, docs), valider via `make check-q` (`4/4 OK`) et commiter le résultat ; ne laisser sous forme de proposition d'OM dans `${STEP_DIR}/final_report.md` que les chantiers hors périmètre ou nécessitant un arbitrage architectural.
