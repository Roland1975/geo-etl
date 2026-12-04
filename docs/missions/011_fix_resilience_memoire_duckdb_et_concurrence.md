# docs/missions/011_fix_resilience_memoire_duckdb_et_concurrence.md
# Mission 011 [READ_ONLY_PLAN] — Résilience Mémoire (`Zero-OOM`), DuckDB, Concurrence `spawn` & Dual-Valhalla
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make sql-probe`, `make schema-probe`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->

## Intention & Périmètre Dédié
- **Finalité** : Auditer la robustesse physique du moteur d'exécution lors des montées en charge sur l'ensemble des périmètres SSOT (`config/csv/perimeters_toi_cfg.csv`) afin d'éliminer tout risque d'OOM, de fuite de connexions/spill/répertoires temporaires, de contention `spawn` ou de blocage réseau Dual-Valhalla.
- **Frontières explicites** : Distinct de `002_fix_performance_run_et_telemetrie.md` (profilage de latence/CPU et optimisation des plans SQL) et de `014_audit_sante_infra_et_frontieres_multi_dag.md` (santé physique `data/infra/` & `data/in/overture/`, manifestes et frontières Multi-DAG).

## Axes d'Exploration Dynamiques (SSOT)
1. **Cycle de Vie Déterministe des Ressources & Vigie `tmp/` (`[GLOBAL-ARC-1]`, `[GLOBAL-ARC-23]`, `[GLOBAL-ARC-40]`)** :
   - Auditer `core/engine.py` (`ConnectionTracker`, `TrackedDuckDBConnection`, `clean_temp_spill()`), `core/base_processor.py` et `executors/base_executor.py` : 100 % des connexions fermées, `conn.unregister()` dans `try/finally`, zéro `gc.collect()`, vigie `[WARN-TMP-DIR-GROWTH]` (`tmp_dir_mb`) et `Spill_MB = 0.0` en fin de run dans `logs/telemetry_heartbeats.parquet`.
2. **Streaming & Parallélisme `spawn` Borné (`[GLOBAL-ARC-39]`, `[GLOBAL-ARC-42]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-44]`, `[GLOBAL-ARC-48]`)** :
   - Vérifier l'allocation asymétrique mémoire/threads par worker `spawn`, l'ordonnancement LPT, la réduction Zero-RAM (`create_chunks_view()`), les exports Parquet ZSTD avec `ROW_GROUP_SIZE` explicite, l'absence de `.fetchall()` non borné et la sûreté des plans `EXPLAIN` via `make sql-probe` (`[META-DRY-BENCHMARK]`).
3. **Résilience HTTP Dual-Valhalla & Caches Partitionnés (`[REG-VAL-11]`, `[REG-VAL-12]`)** :
   - Auditer les clients HTTP (endpoints résolus dynamiquement depuis `config/ini/` `valhalla_api_urls` et `docker-compose.yml`), la fermeture garantie des pools de sessions, les timeouts, le flush incrémental et l'étanchéité des caches partitionnés.

## Règles de Découpage & Livrable
- **Mode strict `READ_ONLY_PLAN`** (`[TOOL-DEVEX-07]`) : `0` mutation Git, `0` exécution `make etl`, respect strict des plafonds fractals de `config/ini/global_dags.ini` (`[fractal_limits]`).
- **Rapport & Manifeste** : Persister le diagnostic de résilience dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).
