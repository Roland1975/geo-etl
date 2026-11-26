# docs/missions/011_fix_resilience_memoire_duckdb_et_concurrence.md
# Mission 11 [WRITE_COMMIT] — Audit de Résilience Mémoire (`Zero-OOM`), DuckDB, Concurrence `spawn` & Dual-Valhalla
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: CODE_SPECS_TESTS_AND_REPORT -->

## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection `make capsule-inspect run=<ref_run>` en phase `inv`, correction directe des écarts en phase `run`, puis rejeu iso-périmètre (`make etl-activate stages="0-100" release=<r> dataset=<d> toi=<t> && make etl` + `make capsule-inspect run=<new_run> compare=<ref_run>`, `Delta_Rows = +0`) uniquement si un fichier pipeline (`main.py`, `core/`, `executors/`, `config/ini/`, `config/csv/`) a été modifié (saut ETL autorisé sinon).
<!-- <<< [TARGET_RUNS_END] -->

## Esprit & Problème à Résoudre
Assurer la robustesse physique du moteur d'exécution lors des montées en charge sur les périmètres SSOT de `perimeters_toi_cfg.csv` (`hainaut`, `namur`, `brussels`, corridor transfrontalier `arlon_luxembourg` et `belgium`) : éliminer tout risque d'explosion RAM (`OOM`), de fuite de connexions ou de fichiers temporaires de spill, de contention entre workers `spawn` ou de blocage réseau face aux conteneurs `valhalla` et `valhalla-2`.

## Invariants & Critères de Succès
- **Cycle de vie déterministe des ressources (`[GLOBAL-ARC-1]`, `[GLOBAL-ARC-23]`, `[GLOBAL-ARC-40]`)** : 100 % des connexions DuckDB passent par `get_duckdb_connection()` / `ConnectionTracker` et sont fermées proprement ; 100 % des répertoires de spill et chunks temporaires sont purgés dans un bloc `finally` (`Spill_MB = 0.0` en fin de run), sans `gc.collect()` manuel.
- **Architecture streaming & parallélisme borné (`[GLOBAL-ARC-39]`, `[GLOBAL-ARC-42]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-44]`, `[GLOBAL-ARC-48]`)** : Allocation asymétrique mémoire/threads par worker `spawn`, ordonnancement LPT, réduction par vues virtuelles Zero-RAM (`create_chunks_view()`), exports Parquet ZSTD avec `ROW_GROUP_SIZE` explicite, et absence d'accumulation Python proportionnelle à la taille du territoire (`.fetchall()` non borné).
- **Résilience HTTP Dual-Valhalla & Cache Incrémental (`[REG-VAL-05]`, `[REG-VAL-09]`, `[REG-VAL-11]`, `[REG-VAL-12]`)** : Distribution Round-Robin équilibrée entre `8002` et `8003`, timeouts respectés, flush incrémental sur disque, fermeture garantie des sessions HTTP, étanchéité du cache incrémental partitionné `H3 Res 6` (`[REG-VAL-11]`) et des isochrones offline `Res 9` (`[REG-VAL-12]`).

## Pistes d'Exploration (phase `inv`)
- Auditer `core/engine.py`, `core/base_processor.py`, `core/base_mapreduce_processor.py`, `executors/base_executor.py`, les processeurs parallèles/Valhalla et les requêtes SQL critiques sous plafond `4GB` (`make sql-probe`) afin de débusquer toute structure en mémoire non bornée, fuite de descripteur ou goulot de sérialisation.

## Contraintes Non-Négociables & Tollgate
- **`[META-BUDGET-PREFLIGHT]` & `[META-DRY-BENCHMARK]`** : `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`), `make sql-probe` (`0` violation sous `4GB`), puis rejeu iso-périmètre des triplets de `target_runs` (`make etl-activate stages="0-100" release=<r> dataset=<d> toi=<t> && make etl` + `make capsule-inspect run=<new_run> compare=<ref_run>`, vérifier `Spill_MB = 0.0` et `Delta_Rows = +0`) si le code d'exécution est modifié.
- Livrable dans `${STEP_DIR}/final_report.md`.
- **`MODE: WRITE_COMMIT` (Diagnostic & Remédiation Directe)** : Corriger directement dans le dépôt les écarts détectés (code, specs YAML, tests, docs), valider via `make check-q` (`4/4 OK`) et commiter le résultat ; ne laisser sous forme de proposition d'OM dans `${STEP_DIR}/final_report.md` que les chantiers hors périmètre ou nécessitant un arbitrage architectural.
