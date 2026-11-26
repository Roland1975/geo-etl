# docs/missions/002_fix_performance_run_et_telemetrie.md
# Mission 02 [WRITE_COMMIT] — Audit de Performance, Ressources & Goulots sur Time Capsule (`data/runs/ISO_*`)
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: CODE_SPECS_TESTS_AND_REPORT -->

## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection `make capsule-inspect run=<ref_run>` en phase `inv`, correction directe des écarts en phase `run`, puis rejeu iso-périmètre (`make etl-activate stages="0-100" release=<r> dataset=<d> toi=<t> && make etl` + `make capsule-inspect run=<new_run> compare=<ref_run>`, `Delta_Rows = +0`) uniquement si un fichier pipeline (`main.py`, `core/`, `executors/`, `config/ini/`, `config/csv/`) a été modifié (saut ETL autorisé sinon).
<!-- <<< [TARGET_RUNS_END] -->

## Esprit & Problème à Résoudre
Identifier et résorber les véritables goulots CPU, RAM, I/O disque et routage HTTP révélés par la télémétrie d'exécution réelle du pipeline (`geo-etl`, `valhalla`, `valhalla-2`), afin de garantir une montée en charge linéaire sur l'ensemble des périmètres SSOT de `perimeters_toi_cfg.csv` (`toi=belgium`, `toi=brussels`, corridors multi-pays `toi=arlon_luxembourg`) sans dégradation de précision (`Delta_Rows = +0`).

## Invariants & Critères de Succès
- **Parité stricte des sorties** : Toute optimisation appliquée doit préserver à l'identique les contrats Parquet (`config/contracts/contract_*.yaml`) et la cardinalité des sorties (`Delta_Rows = +0` sur 100 % des étapes face au run de référence).
- **Sobriété des plans SQL** : Aucune requête ne doit déclencher de produit cartésien, de jointure spatiale non bornée par égalité H3 (`[GLOBAL-ARC-51]`), ni de spill disque évitable.
- **Équilibre Dual-Valhalla** : La charge de routage doit rester équilibrée entre `valhalla` et `valhalla-2` sans goulot séquentiel côté client.

## Pistes d'Exploration (phase `inv`)
- Inspecter d'abord `make capsule-inspect`, puis interroger en DuckDB `logs/telemetry_heartbeats.parquet` et `logs/telemetry_events.parquet` du dernier run `data/runs/ISO_*` pour classer les étapes (`stage_id`) et sous-étapes les plus coûteuses (durée murale, pics/P95 RAM et CPU des 3 conteneurs, spill disque, déséquilibre `V_Imb`).
- Auditer via `make sql-probe` les plans `EXPLAIN (FORMAT JSON)` du Top 5 identifié (pruning Z-Order `[GLOBAL-ARC-50]`, macros bitwise H3 `[GLOBAL-ARC-49]`, pré-agrégations 1NF, ordonnancement LPT `[GLOBAL-ARC-48]`, élagage euclidien amont `[REG-VAL-09]`).

## Contraintes Non-Négociables & Tollgate
- **`[META-TELEMETRY-FIRST]` & `[META-PARQUET-METADATA-ONLY]`** : Jamais de `SELECT *` / `SUMMARIZE` sur les GeoParquet de production (uniquement `parquet_metadata()`), ni de lecture de `tmp/validation_ISO_*.txt` ou `*/audit_samples_*.txt`.
- **`[META-BUDGET-PREFLIGHT]`** : `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`), `make sql-probe`, puis rejeu iso-périmètre de chaque triplet `(release, dataset, toi)` de `target_runs` via `make etl-activate stages="0-100" release=<r> dataset=<d> toi=<t> && make etl` + `make capsule-inspect run=<new_run> compare=<ref_run>` (`Delta_Rows = +0`) si le code pipeline est modifié.
- Livrable dans `${STEP_DIR}/final_report.md` (en-tête 1 ligne).
- **`MODE: WRITE_COMMIT` (Diagnostic & Remédiation Directe)** : Corriger directement dans le dépôt les écarts détectés (code, specs YAML, tests, docs), valider via `make check-q` (`4/4 OK`) et commiter le résultat ; ne laisser sous forme de proposition d'OM dans `${STEP_DIR}/final_report.md` que les chantiers hors périmètre ou nécessitant un arbitrage architectural.
