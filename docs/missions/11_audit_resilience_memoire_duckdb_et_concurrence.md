# docs/missions/11_audit_resilience_memoire_duckdb_et_concurrence.md
# VERSION ID: 03
# Demande Récurrente 11 — Audit de Résilience Mémoire (`Zero-OOM`), DuckDB, Concurrence `spawn` & Dual-Valhalla

## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection `make capsule-inspect run=<ref_run>` en phase `agy-inv`, puis rejeu iso-périmètre `make activate aliases="0-100" release=<r> dataset=<d> toi=<t> && make etl` et comparaison `make capsule-inspect run=<new_run> compare=<ref_run>` (`Delta_Rows = +0`) en phase `agy-run` (repli `uccle_churchill` uniquement si `target_runs` est vide).
<!-- <<< [TARGET_RUNS_END] -->

## Esprit & Problème à Résoudre
Assurer la robustesse physique du moteur d'exécution lors des montées en charge provinciales (`toi_hainaut`, `toi_namur`, `toi_brussels`) et nationale (`toi_belgium`) : éliminer tout risque d'explosion RAM (`OOM`), de fuite de connexions ou de fichiers temporaires de spill, de contention entre workers `spawn` ou de blocage réseau face aux conteneurs `valhalla` et `valhalla-2`.

## Invariants & Critères de Succès
- **Cycle de vie déterministe des ressources (`[GLOBAL-ARC-1]`, `[GLOBAL-ARC-23]`, `[GLOBAL-ARC-40]`)** : 100 % des connexions DuckDB passent par `get_duckdb_connection()` / `ConnectionTracker` et sont fermées proprement ; 100 % des répertoires de spill et chunks temporaires sont purgés dans un bloc `finally` (`Spill_MB = 0.0` en fin de run), sans `gc.collect()` manuel.
- **Architecture streaming & parallélisme borné (`[GLOBAL-ARC-39]`, `[GLOBAL-ARC-42]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-44]`, `[GLOBAL-ARC-48]`)** : Allocation asymétrique mémoire/threads par worker `spawn`, ordonnancement LPT, réduction par vues virtuelles Zero-RAM (`create_chunks_view()`), exports Parquet ZSTD avec `ROW_GROUP_SIZE` explicite, et absence d'accumulation Python proportionnelle à la taille du territoire (`.fetchall()` non borné).
- **Résilience HTTP Dual-Valhalla (`[REG-VAL-05]`, `[REG-VAL-09]`)** : Distribution Round-Robin équilibrée entre `8002` et `8003`, timeouts respectés, flush incrémental sur disque et fermeture garantie des sessions HTTP.

## Pistes d'Exploration (`agy-inv`)
- Auditer `core/engine.py`, `core/base_processor.py`, `core/base_mapreduce_processor.py`, `executors/base_executor.py`, les processeurs parallèles/Valhalla et les requêtes SQL critiques sous plafond `4GB` (`make sql-probe`) afin de débusquer toute structure en mémoire non bornée, fuite de descripteur ou goulot de sérialisation.

## Contraintes Non-Négociables & Tollgate
- **`[META-BUDGET-PREFLIGHT]` & `[META-DRY-BENCHMARK]`** : `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`), `make sql-probe` (`0` violation sous `4GB`), puis rejeu iso-périmètre des triplets de `target_runs` (`make activate aliases="0-100" release=<r> dataset=<d> toi=<t> && make etl` + `make capsule-inspect run=<new_run> compare=<ref_run>`, vérifier `Spill_MB = 0.0` et `Delta_Rows = +0`) si le code d'exécution est modifié.
- Livrable dans `tmp/audit_report_<om_slug>.md`.
