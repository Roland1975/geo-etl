# docs/missions/002_fix_performance_run_et_telemetrie.md
# Mission 002 [READ_ONLY_PLAN] — Performance d'Exécution, Télémétrie & Goulots sur Time Capsule
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make metrics-summary`, `make sql-probe`, `make schema-probe`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->

## Intention & Périmètre Dédié
- **Finalité** : Profiler les temps d'exécution, débits, consommations CPU/RAM et plans SQL à partir de la télémétrie réelle des Time Capsules (`data/runs/iso/ISO_*`) afin d'identifier les goulots d'étranglement et de planifier des optimisations à parité stricte (`Delta_Rows = +0`) sur l'ensemble des périmètres SSOT déclarés dans `config/csv/perimeters_toi_cfg.csv`.
- **Frontières explicites** : Distinct de `011_fix_resilience_memoire_duckdb_et_concurrence.md` (résilience Zero-OOM, fuites de connexions/spill/tmp, concurrence `spawn`) et de `014_audit_sante_infra_et_frontieres_multi_dag.md` (santé disque/manifestes `data/infra/` & `data/in/overture/`, frontières Multi-DAG).

## Axes d'Exploration Dynamiques (SSOT)
1. **Télémétrie Empirique & Classement des Goulots (`[META-TELEMETRY-FIRST]`, `[GLOBAL-ARC-46]`, `[TOOL-DEVEX-09]`)** :
   - Exécuter `make capsule-inspect` et `make metrics-summary`, puis interroger en DuckDB `logs/telemetry_heartbeats.parquet` et `logs/telemetry_events.parquet` pour classer les étapes (`stage_id`) et sous-étapes par durée murale, CPU/RAM P95/max des trois conteneurs (`geo-etl`, `valhalla`, `valhalla-2`), débit `rate_req_s` et déséquilibre `V_Imb`.
   - Respecter strictement `[META-PARQUET-METADATA-ONLY]` (uniquement `parquet_metadata()` sur les GeoParquet de données) et `[META-NO-SAMPLES-TXT-SCAN]`.
2. **Audit des Plans SQL & Ordonnancement (`[META-DRY-BENCHMARK]`, `[TOOL-DEVEX-06]`)** :
   - Valider via `make sql-probe` les plans `EXPLAIN` des étapes les plus coûteuses : efficacité du pruning Z-Order (`[GLOBAL-ARC-50]`), macros bitwise H3 (`[GLOBAL-ARC-49]`), pré-agrégations 1NF, ordonnancement LPT (`[GLOBAL-ARC-48]`) et absence de produit cartésien ou jointure spatiale non bornée par égalité H3 (`[GLOBAL-ARC-51]`).
3. **Efficacité du Routage & Cache Dual-Valhalla (`[REG-VAL-09]`, `[REG-VAL-11]`, `[REG-VAL-12]`)** :
   - Mesurer la qualité de l'élagage euclidien amont, le coalescing des matrices, le taux de réutilisation du cache partitionné et l'équilibrage de charge entre les services Valhalla déclarés dans `config/ini/` et `docker-compose.yml`.

## Règles de Découpage & Livrable
- **Mode strict `READ_ONLY_PLAN`** (`[TOOL-DEVEX-07]`) : `0` mutation Git, `0` exécution `make etl`, respect strict des plafonds fractals résolus depuis `config/ini/global_dags.ini` (`[fractal_limits]`) dans les lots planifiés.
- **Rapport & Manifeste** : Persister le classement chiffré et les plans `EXPLAIN` dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : sous-lots `WRITE_COMMIT` atomiques, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd` pour valider `Delta_Rows = +0`).
