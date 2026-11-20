# docs/missions/11_audit_resilience_memoire_duckdb_et_concurrence.md
# VERSION ID: 01
# Demande Récurrente 11 — Audit de Résilience Mémoire (`Zero-OOM`), DuckDB, Concurrence `spawn` & Dual-Valhalla

## Contexte & Objectif
Garantir la tenue en charge déterministe (`Zero-OOM`, `Zero-Deadlock`, `Zero-Spill-Leak`) du pipeline lors des exécutions provinciales (`toi_hainaut`, `toi_namur`, `toi_brussels`) et nationales (`toi_belgium`) en auditant de manière statique et architecturale tous les mécanismes de confinement mémoire DuckDB, de parallélisme multi-processus `spawn`, d'écriture Parquet throttled, de vues virtuelles Zero-RAM et de résilience HTTP vers les conteneurs `valhalla` (`8002`) et `valhalla-2` (`8003`).

## Garde-Fous Méthodologiques Obligatoires
- **`[META-BUDGET-PREFLIGHT]`** : Lire `tmp/repo_tree.txt` en une seule passe et exécuter `make budget` avant toute modification (`0 NEAR >= 85%`).
- **`[META-DRY-BENCHMARK]`** : Exécuter `make sql-probe` (qui teste les plans `EXPLAIN (FORMAT JSON)` sous un plafond strict `SET memory_limit='4GB'`) pour vérifier qu'aucune requête SQL ne déclenche de produit cartésien ou de bufferisation non bornée (`[GLOBAL-ARC-51]`).
- **`PRIMARY_KEY_ID_NOMENCLATURE`** : Désigner toutes les étapes exclusivement par leur `stage_id`.

## Périmètre d'Inspection & Actions
1. **Confinement des Connexions DuckDB, Allocation Asymétrique & Purge des Spills (`[GLOBAL-ARC-1]`, `[GLOBAL-ARC-11]`, `[GLOBAL-ARC-23]`, `[GLOBAL-ARC-40]`, `[GLOBAL-ARC-42]`)** :
   - Vérifier dans `core/engine.py`, `core/base_processor.py`, `core/base_mapreduce_processor.py` et `executors/base_executor.py` que :
     - 100 % des connexions passent par `get_duckdb_connection()` et sont enregistrées/désenregistrées dans le singleton `ConnectionTracker` (`audit_connections()`) ;
     - les workers `spawn` (`init_worker_connection()`) divisent asymétriquement `memory_limit` et `threads` par le nombre de workers actifs (`[GLOBAL-ARC-42]`) ;
     - chaque répertoire temporaire de spill et workspace de chunks est systématiquement purgé dans un bloc `finally` via `clean_temp_spill()` / `proc.cleanup()`, sans appel manuel à `gc.collect()` (`[GLOBAL-ARC-40]`).
2. **Parallélisme `spawn` LPT, Throttling Parquet & Vues Virtuelles Zero-RAM (`[GLOBAL-ARC-39]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-44]`, `[GLOBAL-ARC-48]`)** :
   - Vérifier dans `build_entity_store`, `build_entity_clipped_store` et `snap_facade_entities_res12` que le découpage en micro-lots suit l'ordonnancement LPT (*Longest Processing Time*) via `run_spawn_process_pool()` (`[GLOBAL-ARC-48]`) et que la phase Reduce assemble les chunks Parquet via `create_chunks_view()` sans matérialisation RAM intermédiaire (`[GLOBAL-ARC-44]`).
   - Vérifier que 100 % des exports `COPY ... TO ... (FORMAT PARQUET)` appliquent `ROW_GROUP_SIZE` et `COMPRESSION ZSTD` (`[GLOBAL-ARC-43]`).
   - Traquer dans `core/logic_*.py` et `core/mixins/**/*.py` tout `.fetchall()` ou structure Python en mémoire susceptible de croître linéairement avec la taille de `toi_belgium`, et vérifier qu'aucun callback HTTP ou UDF pure n'exécute de requête SQL imbriquée (`[GLOBAL-ARC-39]`).
3. **Résilience Réseau Dual-Valhalla & Coalescence de Matrices (`[REG-VAL-05]`, `[REG-VAL-09]`)** :
   - Auditer `core/utils/execution/exec_batch_runner.py`, `core/logic_route_valhalla_sparse_res11.py` et `core/logic_probe_regional_macro_routes.py` : distribution Round-Robin entre `valhalla_api_urls` (`8002` et `8003`), respect de `valhalla_timeout_sec`, flush incrémental sur disque par seuil `chunk_flush_min_rows` et fermeture garantie des sessions HTTP.

## Tollgate de Validation & Livrable
1. Exécuter `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`).
2. Exécuter `make sql-probe` (`0` violation sous plafond `4GB`).
3. Si le code d'exécution a été modifié, exécuter `make activate aliases="0-100" toi=uccle_churchill dataset=uccle_churchill && make etl` suivi de `make capsule-inspect` (vérifier `Spill_MB = 0.0` en fin de run et `0` connexion DuckDB résiduelle).
4. Rédiger le rapport complet dans `tmp/audit_report_<om_slug>.md`.
