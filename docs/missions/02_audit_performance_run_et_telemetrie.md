# docs/missions/02_audit_performance_run_et_telemetrie.md
# VERSION ID: 01
# Demande Récurrente 02 — Audit de Performance, Ressources & Goulots sur Time Capsule (`data/runs/ISO_*`)

## Contexte & Objectif
Auditer empiriquement les performances d'exécution, l'empreinte mémoire/CPU des 3 conteneurs Docker (`geo-etl`, `valhalla`, `valhalla-2`), le spill disque DuckDB et les plans d'exécution SQL de la dernière Time Capsule disponible dans `data/runs/ISO_*` à partir des tables Parquet ZSTD de télémétrie, puis appliquer les optimisations chirurgicales pertinentes à iso-résultats (`Delta_Rows = +0`).

## Garde-Fous Méthodologiques Obligatoires
- **`[META-TELEMETRY-FIRST]`** : Exécuter `make capsule-inspect` en tout premier avant toute lecture de `execution_*.log` (`< 90` lignes) ou des rapports `**/reports/*.txt`. Interdiction absolue de lire les bundles monolithiques `tmp/validation_ISO_*.txt`.
- **`[META-PARQUET-METADATA-ONLY]`** : Interdiction formelle d'exécuter `SELECT *` ou `SUMMARIZE` sur les GeoParquet de production (`<idx>_<stage>/*.parquet`) — utiliser exclusivement `parquet_metadata()` / `parquet_file_metadata()`. En revanche, `SELECT *` via DuckDB est explicitement autorisé sur `<run_dir>/logs/telemetry_heartbeats.parquet`, `<run_dir>/logs/telemetry_events.parquet` et `<run_dir>/<idx>_<stage>/reports/audit_*.parquet`.
- **`[META-NO-SAMPLES-TXT-SCAN]`** : Exclure systématiquement `*/audit_samples_*.txt`.
- **`[META-DRY-BENCHMARK]`** : Valider tout changement SQL ou routage en lecture seule via `make sql-probe stage=<stage_id> sample_blocks=5` sous plafond `4GB` (`[GLOBAL-ARC-51]`) avant tout run ETL.

## Périmètre d'Inspection & Actions
1. **Forensique Télémétrie Parquet (`telemetry_heartbeats.parquet` & `telemetry_events.parquet`)** :
   - Exécuter `make capsule-inspect` (et `make capsule-inspect stage=<stage_id> logs=1` sur les étapes critiques) puis interroger via DuckDB les tables `logs/telemetry_heartbeats.parquet` et `logs/telemetry_events.parquet` du dernier run `data/runs/ISO_*`.
   - Extraire et classer le **Top 5 des étapes (`stage_id`) et sous-étapes (`sub_step`)** selon :
     - la durée murale (`elapsed_s`) et le débit (`rate_req_s`) ;
     - le pic et le P95 RAM/CPU des 3 conteneurs (`etl_ram_mb`, `etl_cpu_pct`, `valhalla1_ram_mb`, `valhalla1_cpu_pct`, `valhalla2_ram_mb`, `valhalla2_cpu_pct`) ;
     - le volume de spill disque DuckDB (`temp_spill_files`, `temp_spill_mb`) ;
     - l'équilibre de charge Round-Robin entre `valhalla` et `valhalla-2` (`V_Imb` sur `route_valhalla_sparse_res11` et `probe_regional_macro_routes`).
2. **Audit des Plans d'Exécution SQL & du Partitionnement Z-Order H3 (`make sql-probe`)** :
   - Exécuter `make sql-probe` sur l'ensemble des étapes SQL et cibler avec `make sql-probe stage=<stage_id> sample_blocks=5` les étapes identifiées dans le Top 5.
   - Vérifier dans le plan `EXPLAIN (FORMAT JSON)` :
     - l'absence totale de produit cartésien ou de jointure spatiale non bornée par un prédicat d'égalité H3 (`[GLOBAL-ARC-51]`) ;
     - l'absence de `UNNEST` ou de `STRUCT_PACK` intermédiaire dans le sous-DAG d'isochrones (`[GLOBAL-ARC-45]`) ;
     - l'utilisation effective des macros bitwise C++ (`h3_to_parent_macro`, `[GLOBAL-ARC-49]`) et du tri spatial Z-Order (`[GLOBAL-ARC-50]`) pour le *row-group pruning* Parquet.
3. **Optimisations Chirurgicales & Vérification de Non-Régression (`Delta_Rows = +0`)** :
   - Appliquer *in-place* (dans le respect strict du budget `make budget`, `0 NEAR >= 85%`) les optimisations identifiées : pré-agrégation 1NF, ordonnancement LPT (*Longest Processing Time*), calibrage des tailles de micro-lots ou élagage euclidien amont (`[REG-VAL-09]`).
   - Vérifier que les schémas `config/contracts/contract_*.yaml` et la cardinalité des sorties demeurent strictement invariants.

## Tollgate de Validation & Livrable
1. Exécuter `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`).
2. Exécuter `make sql-probe` (`0` violation statique ou `EXPLAIN`).
3. Exécuter un smoke-run de validation `make activate aliases="0-100" toi=uccle_churchill dataset=uccle_churchill && make etl` puis comparer avec le run de référence via `make capsule-inspect compare=<ref_run_id>` (vérifier `Delta_Rows = +0` sur 100 % des étapes comparables).
4. Rédiger le rapport complet (incluant les tableaux comparatifs Avant/Après de télémétrie) dans `tmp/audit_report_<om_slug>.md`.
