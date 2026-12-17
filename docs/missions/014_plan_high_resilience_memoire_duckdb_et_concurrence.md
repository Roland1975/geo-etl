# docs/missions/014_plan_high_resilience_memoire_duckdb_et_concurrence.md
# Mission 014 [READ_ONLY_PLAN] — Résilience Mémoire (`Zero-OOM`), DuckDB, Concurrence `spawn` & Dual-Valhalla
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer la robustesse physique du moteur d'exécution lors des montées en charge sur l'ensemble des périmètres SSOT (`config/csv/perimeters_toi_cfg.csv`) afin d'éliminer tout risque d'OOM, de fuite de connexions/spill/répertoires temporaires, de contention `spawn` ou de blocage réseau Dual-Valhalla.
- **Topologie `4` DAGs / `29` Étapes & Garde-Fous OPS** : Couvre `7` `iso`, `9` `infra` (`00/05/10/20/30/40/45/50/55`), `9` `overture` (`00/10/20/30/40/48/50/58/60`) et `4` `exports` (`exp_build_canonical_packs` Z-Order chunked, `exp_build_rollups_and_gis`, hardlinks zéro-copie Stages `30-40`, DooD `geo-sandbox` Stage 40), sous discipline stricte `[OPS-VALHALLA-MEM]`, `[OPS-CONCURRENCY-GUARD]` et streaming ZSTD frontière `radial_offset` Stage 52.
- **Frontières explicites** : Distinct de `002_plan_medium_performance_run_et_telemetrie.md` (profilage de latence/CPU et optimisation des plans SQL) et de `017_plan_medium_sante_infra_et_frontieres_multi_dag.md` (santé physique `data/infra/`, `data/in/overture/`, `data/pins/` dont `data/pins/exports/commercial_v1_0` (`pin:commercial_v1_0`, `0` symlink actif legacy)).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make capsule-inspect && make sql-probe stage=all` (+ requête DuckDB ciblée sur `logs/telemetry_heartbeats.parquet` `29` col. pour pics `etl_ram_mb`, `valhalla1_ram_mb`, `valhalla2_ram_mb`, `etl_pids`, `temp_spill_mb` et `tmp_dir_mb`).
- **Seuils effectifs `0 NEAR` (`< 85%` de `[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=297L`, `SQL<=101L`, `TOOL<=212L`, `TEST<=212L`, `INI<=118L`, `YAML_SPEC<=38L`, `conftest<=50L`.
- **Critère d'arrêt fermé & report des cotes** : N'ouvrir un processeur, mixin ou script SQL que sur pic RAM/spill, `Spill_MB > 0`, alerte `[WARN-TMP-DIR-GROWTH]`, risque `sql-probe` ou module listé ci-dessous ; reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict des plafonds fractals `0 NEAR` (`config/ini/global_dags.ini`) et des garde-fous `[OPS-VALHALLA-MEM]` / `[OPS-CONCURRENCY-GUARD]`.
- **Livrable `AUTO_PLAN_MANIFEST` & checklist anti-pièges** : Persister le diagnostic de résilience dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` conforme à `auto_spawn_read_only_contract` (`meta_prompt.yaml`) : `<= 12` fichiers hors `docs/` par sous-lot `WRITE_COMMIT`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, mention *"édition iso-lignes"* si `NL >= 80% MAXL`, `requires_etl_replay: true` strict (même sur `tools/`/`docs/`), `4` jetons `validation_cmd` (`make iso-activate`, `make etl`, `make capsule-inspect`, `compare=`), `0` directive lecture seule dans le bloc YAML et `0` chevron hors whitelist CLI (utiliser `{stage}`, `{slug}`).
- **Règle modèles enfants** : Déclarer `inv_model: "gemini-4-neon-high"` et `run_model: "gemini-4-neon-medium"` dans le manifeste si un sous-lot touche `core/sql/` ou un mixin `core/` à marge `< 10 L`.

## Pistes d'Exploration
1. **Cycle de Vie Déterministe des Ressources & Purge Inter-Vagues (`[GLOBAL-ARC-1]`, `[GLOBAL-ARC-23]`, `[GLOBAL-ARC-40]`, `[OPS-CONCURRENCY-GUARD]`)** :
   - Auditer `core/engine.py` (`ConnectionTracker`, `TrackedDuckDBConnection`, `clean_temp_spill()`), `core/base_processor.py` et `executors/base_executor.py` : 100 % des connexions fermées, `conn.unregister()` dans `try/finally`, zéro `gc.collect()`, `DROP TABLE IF EXISTS` explicite inter-vagues (`core/mixins/infra_build_routing_pillars/mixin_infra_probes_and_manifest.py`, Stage 52), vigie `[WARN-TMP-DIR-GROWTH]` et `Spill_MB = 0.0` en fin de run.
2. **Streaming ZSTD Stage 52, Exports Chunked & Parallélisme `spawn` Borné (`[GLOBAL-ARC-39]`, `[GLOBAL-ARC-42]`..`[GLOBAL-ARC-44]`, `[GLOBAL-ARC-48]`)** :
   - Auditer le streaming Parquet ZSTD frontière `radial_offset` de Stage 52 (`core/mixins/build_wide_feature_table_res12/mixin_wide_res12_radial_offset.py`, `core/utils/execution/exec_wide12_radial_borders.py`), `exp_build_canonical_packs` (Z-Order chunked), `exp_build_rollups_and_gis`, les hardlinks zéro-copie Stages `30-40` et le conteneur DooD `geo-sandbox` Stage 40 (`core/mixins/exp_validate_sandbox_and_publish/mixin_exp_sandbox_docker.py`).
   - Contrôler l'allocation asymétrique workers `spawn`, `OPENBLAS_NUM_THREADS=1` / `OMP_NUM_THREADS=1` (`core/utils/execution/exec_valhalla_habitable_index.py`), `pillars_memory_limit_gb=32`, `h3_res6_wave_size=64..128`, `create_chunks_view()`, `ROW_GROUP_SIZE` ZSTD et l'absence de `.fetchall()` non borné.
3. **Cycle de Vie `[OPS-VALHALLA-MEM]` & Résilience HTTP Dual-Valhalla (`[REG-VAL-11]`, `[REG-VAL-12]`)** :
   - Vérifier la discipline `[OPS-VALHALLA-MEM]` (`make valhalla-restart` avant INFRA `40/45/50/55`, `make valhalla-stop` avant OVERTURE ou ISO v3 — Valhalla OFF, `V1_RAM=0`, `V2_RAM=0`, `0` HTTP — et `make valhalla-start` avant le prochain run INFRA) ainsi que Dual-Valhalla `2x12` (`docker-compose.yml`, `valhalla_api_urls`), fermeture des pools HTTP, timeouts et flush incrémental `h3_res6_v3`.

## Validation
- `git status --short && make budget && make capsule-inspect && make sql-probe stage=all`
- Vérifier la présence du diagnostic de résilience, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make sql-probe`, `make schema-probe`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
