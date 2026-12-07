# docs/missions/002_fix_performance_run_et_telemetrie.md
# Mission 002 [READ_ONLY_PLAN] — Performance d'Exécution, Télémétrie & Goulots sur Time Capsule
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Profiler les temps d'exécution, débits, consommations CPU/RAM et plans SQL à partir de la télémétrie réelle des Time Capsules (`data/runs/iso/ISO_*`, `data/runs/infra/INFRA_*`, `data/runs/overture/OVERTURE_*`) afin d'identifier les goulots d'étranglement et de planifier des optimisations à parité stricte (`Delta_Rows = +0`) sur les périmètres SSOT déclarés dans `config/csv/perimeters_toi_cfg.csv`.
- **Séparation ISO v3 vs INFRA v3** : Distinguer explicitement **ISO v3** (`7` étapes `15/21/25/31/37/38/52`, Valhalla OFF, `V1_RAM=0`, `V2_RAM=0`, `0` appel HTTP, Stage 21 `0` raw Overture, Stage 52 consommation pyramide `h3_res6_v3` + streaming ZSTD frontière `radial_offset` + Option C `make capsule-audit`) et **INFRA v3** (`9` étapes dont `40/45/50/55`, Dual-Valhalla `2x12` actif uniquement en INFRA).
- **Frontières explicites** : Distinct de `011_fix_resilience_memoire_duckdb_et_concurrence.md` (résilience Zero-OOM, fuites de connexions/spill/tmp, concurrence `spawn`) et de `014_audit_sante_infra_et_frontieres_multi_dag.md` (santé disque/manifestes `data/infra/` & `data/in/overture/`, frontières Multi-DAG).

## Faits & Mesures
- **Sondes télémétrie & registre** : Relever les métriques via `make capsule-inspect`, `make metrics-summary`, `make metrics-matrix` et requêtes DuckDB sur `logs/telemetry_heartbeats.parquet` (`29` colonnes) et `logs/telemetry_events.parquet` (`[META-TELEMETRY-FIRST]`).
- **Calibrage `[OPS-TIMEOUT-GUARD]`** : Évaluer les durées nominales + marge `+35%` via `make metrics-forecast` pour garantir un total `<= 60%` de `batch.max_timeout_sec` (`config/ini/global_dags.ini`).
- **Discipline d'audit** : Respecter strictement `[META-PARQUET-METADATA-ONLY]` (uniquement `parquet_metadata()` sur les GeoParquet de données) et `[META-NO-SAMPLES-TXT-SCAN]`.

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict des plafonds fractals résolus depuis `config/ini/global_dags.ini` (`[fractal_limits]`) dans les lots planifiés.
- **Livrable `AUTO_PLAN_MANIFEST`** : Persister le classement chiffré et les plans `EXPLAIN` dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : sous-lots `WRITE_COMMIT` atomiques `<= 12` fichiers hors `docs/`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd` pour valider `Delta_Rows = +0`).

## Pistes d'Exploration
1. **Télémétrie Empirique & Classement des Goulots (`[META-TELEMETRY-FIRST]`, `[GLOBAL-ARC-46]`, `[TOOL-DEVEX-09]`)** :
   - Exécuter `make capsule-inspect`, `make metrics-summary` et `make metrics-matrix`, puis interroger en DuckDB `logs/telemetry_heartbeats.parquet` (`29` colonnes) et `logs/telemetry_events.parquet` pour classer les étapes (`stage_id`) et sous-étapes par durée murale, CPU/RAM P95/max (`geo-etl`, `valhalla`, `valhalla-2`), spill disque et débit `rate_req_s`.
   - En **ISO v3**, contrôler que Valhalla reste OFF (`V1_RAM=0`, `V2_RAM=0`, `0` appel HTTP) et profiler prioritairement Stage 21 (`0` raw Overture), Stage 37/38 et Stage 52 (pyramide `h3_res6_v3`, streaming ZSTD frontière `radial_offset`, Option C `make capsule-audit`).
2. **Audit des Plans SQL & Ordonnancement (`[META-DRY-BENCHMARK]`, `[TOOL-DEVEX-06]`)** :
   - Valider via `make sql-probe` les plans `EXPLAIN` des étapes les plus coûteuses : efficacité du pruning Z-Order (`[GLOBAL-ARC-50]`), macros bitwise H3 (`[GLOBAL-ARC-49]`), pré-agrégations 1NF (`[GLOBAL-ARC-45]`), ordonnancement LPT (`[GLOBAL-ARC-48]`) et absence de produit cartésien ou jointure spatiale non bornée par égalité H3 (`[GLOBAL-ARC-51]`).
3. **Cycle de Vie Dual-Valhalla, Concurrence & Prévision (`[OPS-VALHALLA-MEM]`, `[OPS-CONCURRENCY-GUARD]`, `[OPS-TIMEOUT-GUARD]`, `[REG-VAL-09]`, `[REG-VAL-11]`, `[REG-VAL-12]`)** :
   - Sur **INFRA v3** (`40/45/50/55`), mesurer l'élagage euclidien amont, le coalescing des matrices, le taux de réutilisation du cache partitionné `h3_res6_v3`, l'équilibrage `V_Imb` Dual-Valhalla `2x12` (`docker-compose.yml`), la discipline `make valhalla-restart` / `make valhalla-stop` / `make valhalla-start` et les plafonds `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`, `DROP TABLE IF EXISTS` inter-vagues/passes, `pillars_memory_limit_gb=32` et `h3_res6_wave_size`.
   - Recalibrer les prévisions de durée par périmètre via `make metrics-forecast` (`<= 60%` de `batch.max_timeout_sec`).

## Validation
- `git status --short && make budget && make metrics-summary`
- Vérifier la présence du classement chiffré, des plans `EXPLAIN` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make metrics-summary`, `make sql-probe`, `make schema-probe`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
