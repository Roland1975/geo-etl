# docs/missions/011_fix_resilience_memoire_duckdb_et_concurrence.md
# Mission 011 [READ_ONLY_PLAN] — Résilience Mémoire (`Zero-OOM`), DuckDB, Concurrence `spawn` & Dual-Valhalla
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer la robustesse physique du moteur d'exécution lors des montées en charge sur l'ensemble des périmètres SSOT (`config/csv/perimeters_toi_cfg.csv`) afin d'éliminer tout risque d'OOM, de fuite de connexions/spill/répertoires temporaires, de contention `spawn` ou de blocage réseau Dual-Valhalla.
- **Garde-fous V3 & Multi-DAG** : Applique strictement `[OPS-VALHALLA-MEM]`, `[OPS-CONCURRENCY-GUARD]` et le streaming Parquet ZSTD frontière `radial_offset` de Stage 52 sur la topologie aplatie `25` étapes (`7` `iso`, `9` `infra` `40/45/50/55`, `9` `overture` `48/50/58/60`).
- **Frontières explicites** : Distinct de `002_fix_performance_run_et_telemetrie.md` (profilage de latence/CPU et optimisation des plans SQL) et de `014_audit_sante_infra_et_frontieres_multi_dag.md` (santé physique `data/infra/` & `data/in/overture/`, manifestes et frontières Multi-DAG).

## Faits & Mesures
- **Télémétrie cgroup v2 & spill (`[META-TELEMETRY-FIRST]`)** : Relever via `make capsule-inspect` et requêtes DuckDB sur `logs/telemetry_heartbeats.parquet` (`29` colonnes) les pics `etl_ram_mb`, `valhalla1_ram_mb`, `valhalla2_ram_mb`, `etl_pids`, `temp_spill_mb` (`Spill_MB = 0.0` en fin de run) et `tmp_dir_mb` (`[WARN-TMP-DIR-GROWTH]`).
- **Validation des plans SQL** : Contrôler les opérateurs mémoire et anti-Cross-Join via `make sql-probe` (`[META-DRY-BENCHMARK]`) et l'état fractal via `make budget`.

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict des plafonds fractals résolus depuis `config/ini/global_dags.ini` (`[fractal_limits]`) et des garde-fous `[OPS-VALHALLA-MEM]` / `[OPS-CONCURRENCY-GUARD]`.
- **Livrable `AUTO_PLAN_MANIFEST`** : Persister le diagnostic de résilience dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques `<= 12` fichiers hors `docs/`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).

## Pistes d'Exploration
1. **Cycle de Vie Déterministe des Ressources & Purge Inter-Vagues (`[GLOBAL-ARC-1]`, `[GLOBAL-ARC-23]`, `[GLOBAL-ARC-40]`, `[OPS-CONCURRENCY-GUARD]`)** :
   - Auditer `core/engine.py` (`ConnectionTracker`, `TrackedDuckDBConnection`, `clean_temp_spill()`), `core/base_processor.py` et `executors/base_executor.py` : 100 % des connexions fermées, `conn.unregister()` dans `try/finally`, zéro `gc.collect()`, `DROP TABLE IF EXISTS` explicite inter-vagues/passes (`core/mixins/infra_build_routing_pillars/mixin_infra_probes_and_manifest.py`, Stage 52), vigie `[WARN-TMP-DIR-GROWTH]` et `Spill_MB = 0.0` en fin de run.
2. **Streaming ZSTD Frontière Stage 52 & Parallélisme `spawn` Borné (`[GLOBAL-ARC-39]`, `[GLOBAL-ARC-42]`..`[GLOBAL-ARC-44]`, `[GLOBAL-ARC-48]`, `[OPS-CONCURRENCY-GUARD]`)** :
   - Auditer le streaming Parquet ZSTD frontière `radial_offset` de Stage 52 (`core/mixins/build_wide_feature_table_res12/mixin_wide_res12_radial_offset.py`, `core/utils/execution/exec_wide12_radial_borders.py`, `persist_intermediate_borders`, `border_window_size`) ainsi que l'allocation asymétrique workers `spawn`, le plafonnement `OPENBLAS_NUM_THREADS=1` et `OMP_NUM_THREADS=1` (`core/utils/execution/exec_valhalla_habitable_index.py`), la pré-indexation O(1) de `ov_origins_res11.parquet`, `pillars_memory_limit_gb=32` et `h3_res6_wave_size=64..128`.
   - Vérifier la réduction Zero-RAM (`create_chunks_view()`), les exports Parquet ZSTD avec `ROW_GROUP_SIZE` explicite, l'absence de `.fetchall()` non borné et la sûreté des plans `EXPLAIN` via `make sql-probe`.
3. **Cycle de Vie `[OPS-VALHALLA-MEM]` & Résilience HTTP Dual-Valhalla (`[REG-VAL-11]`, `[REG-VAL-12]`)** :
   - Vérifier la discipline `[OPS-VALHALLA-MEM]` (`make valhalla-restart` avant INFRA `40/45/50/55`, `make valhalla-stop` avant OVERTURE ou ISO v3 — Valhalla OFF, `V1_RAM=0`, `V2_RAM=0`, `0` HTTP — et `make valhalla-start` avant le prochain run INFRA) ainsi que la configuration Dual-Valhalla `2x12` (`docker-compose.yml`, `valhalla_api_urls`), la fermeture garantie des pools HTTP, les timeouts et le flush incrémental des caches partitionnés `h3_res6_v3`.

## Validation
- `git status --short && make budget && make capsule-inspect`
- Vérifier la présence du diagnostic de résilience et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make sql-probe`, `make schema-probe`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
