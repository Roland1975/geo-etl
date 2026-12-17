# docs/missions/002_plan_medium_performance_run_et_telemetrie.md
# Mission 002 [READ_ONLY_PLAN] — Performance d'Exécution, Télémétrie & Goulots sur Time Capsule
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Profiler les temps d'exécution, débits, consommations CPU/RAM et plans SQL à partir de la télémétrie réelle des Time Capsules sur les `4` DAGs / `29` étapes (`data/runs/iso/ISO_*`, `data/runs/infra/INFRA_*`, `data/runs/overture/OVERTURE_*`, `data/runs/exports/EXP_*` stages `10/20/30/40`, `28` CSV SSOT, `29` contrats Parquet, `6` `makefiles/*.mk`, `90` specs `REG-EXP-01..04` & `TOOL-DEVEX-12..16`) afin d'identifier les goulots d'étranglement et planifier des optimisations à parité stricte (`Delta_Rows = +0`) sur les périmètres `config/csv/perimeters_toi_cfg.csv`.
- **Séparation ISO v3 vs INFRA v3** : Distinguer explicitement **ISO v3** (`7` étapes `15/21/25/31/37/38/52`, Valhalla OFF, `V1_RAM=0`, `V2_RAM=0`, `0` appel HTTP, Stage 21 `0` raw Overture, Stage 52 consommation pyramide `h3_res6_v3` + streaming ZSTD frontière `radial_offset` + Option C `make capsule-audit`) et **INFRA v3** (`9` étapes dont `40/45/50/55`, Dual-Valhalla `2x12` actif uniquement en INFRA).
- **Frontières explicites** : Distinct de `014_plan_high_resilience_memoire_duckdb_et_concurrence.md` (résilience Zero-OOM, fuites de connexions/spill/tmp, concurrence `spawn`) et de `017_plan_medium_sante_infra_et_frontieres_multi_dag.md` (santé disque/manifestes `data/infra/`, `data/in/overture/` & `data/pins/exports/commercial_v1_0`, frontières Multi-DAG).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make capsule-inspect && make metrics-summary && make metrics-matrix && make sql-probe stage=all` (+ requêtes DuckDB ciblées sur `logs/telemetry_heartbeats.parquet` `29` col. et `logs/telemetry_events.parquet`, `[META-TELEMETRY-FIRST]`).
- **Seuils effectifs `0 NEAR` (`< 85%` de `[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`) & calibrage `[OPS-TIMEOUT-GUARD]`** : `PROD<=297L`, `SQL<=101L`, `TOOL<=212L`, `TEST<=212L`, `INI<=118L`, `YAML_SPEC<=38L`, `conftest<=50L` ; durées nominales + `+35%` QA via `make metrics-forecast` strictement `<= 60%` de `batch.max_timeout_sec` ; `[META-PARQUET-METADATA-ONLY]` et `[META-NO-SAMPLES-TXT-SCAN]`.
- **Critère d'arrêt fermé & report des cotes** : N'ouvrir que les étapes du top-3 durée/RAM/spill ou les scripts en alerte `EXPLAIN` (`make sql-probe stage=all`) ; reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict des plafonds fractals `0 NEAR` et de la parité métier (`Delta_Rows = +0`).
- **Livrable `AUTO_PLAN_MANIFEST` & checklist anti-pièges** : Persister le classement chiffré et les plans `EXPLAIN` dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` conforme à `auto_spawn_read_only_contract` (`meta_prompt.yaml`) : `<= 12` fichiers hors `docs/` par sous-lot `WRITE_COMMIT`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, mention *"édition iso-lignes"* si `NL >= 80% MAXL`, `requires_etl_replay: true` strict (même sur `tools/`/`docs/`), `4` jetons `validation_cmd` (`make iso-activate`, `make etl`, `make capsule-inspect`, `compare=`), `0` directive lecture seule dans le bloc YAML et `0` chevron hors whitelist CLI (utiliser `{stage}`, `{slug}`).
- **Règle modèles enfants** : Déclarer `inv_model: "gemini-4-neon-high"` et `run_model: "gemini-4-neon-medium"` pour tout sous-lot d'optimisation SQL/UDF ou touchant un mixin proche plafond.

## Pistes d'Exploration
1. **Télémétrie Empirique & Classement des Goulots (`[META-TELEMETRY-FIRST]`, `[GLOBAL-ARC-46]`, `[TOOL-DEVEX-09]`)** :
   - Exploiter `make capsule-inspect`, `make metrics-summary`, `make metrics-matrix` et DuckDB sur `logs/telemetry_heartbeats.parquet` (`29` colonnes) / `logs/telemetry_events.parquet` pour classer les étapes (`stage_id`) et sous-étapes sur les `4` DAGs (`ISO_*`, `INFRA_*`, `OVERTURE_*`, `EXP_*`) par durée murale, CPU/RAM P95/max (`geo-etl`, `valhalla`, `valhalla-2`), spill disque et débit `rate_req_s`.
   - En **ISO v3**, vérifier que Valhalla reste OFF (`V1_RAM=0`, `V2_RAM=0`, `0` appel HTTP) et profiler en priorité Stage 21 (`0` raw Overture), Stage 37/38, Stage 52 (pyramide `h3_res6_v3`, streaming ZSTD frontière `radial_offset`, Option C `make capsule-audit`) ainsi que les stages `exports` `10/20/30/40`.
2. **Audit des Plans SQL & Ordonnancement (`[META-DRY-BENCHMARK]`, `[TOOL-DEVEX-06]`)** :
   - Inspecter via `make sql-probe stage=all` (`17` dossiers SQL incluant `exp_build_canonical_packs` et `exp_build_rollups_and_gis`) les plans `EXPLAIN` des étapes coûteuses : pruning Z-Order (`[GLOBAL-ARC-50]`), macros bitwise H3 (`[GLOBAL-ARC-49]`), pré-agrégations 1NF (`[GLOBAL-ARC-45]`), ordonnancement LPT (`[GLOBAL-ARC-48]`) et absence de `CROSS_PRODUCT` ou jointure spatiale non bornée par égalité H3 (`[GLOBAL-ARC-51]`).
3. **Cycle de Vie Dual-Valhalla, Concurrence & Prévision (`[OPS-VALHALLA-MEM]`, `[OPS-CONCURRENCY-GUARD]`, `[OPS-TIMEOUT-GUARD]`, `[REG-VAL-09]`, `[REG-VAL-11]`, `[REG-VAL-12]`)** :
   - Sur **INFRA v3** (`40/45/50/55`), mesurer l'élagage euclidien amont, le coalescing des matrices, le taux de réutilisation du cache partitionné `h3_res6_v3`, l'équilibrage `V_Imb` Dual-Valhalla `2x12` (`docker-compose.yml`), la discipline `make valhalla-restart` / `make valhalla-stop` / `make valhalla-start` et les plafonds `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`, `DROP TABLE IF EXISTS` inter-vagues, `pillars_memory_limit_gb=32` et `h3_res6_wave_size`.
   - Recalibrer les prévisions de durée par périmètre via `make metrics-forecast` (`<= 60%` de `batch.max_timeout_sec`).

## Validation
- `git status --short && make budget && make metrics-summary && make sql-probe stage=all`
- Vérifier la présence du classement chiffré, des plans `EXPLAIN`, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make metrics-summary`, `make sql-probe`, `make schema-probe`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
