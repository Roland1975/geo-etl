# docs/missions/014_audit_sante_infra_et_frontieres_multi_dag.md
# Mission 14 [READ_ONLY] — Santé de l'Infrastructure (`data/infra`), Data Lake Silver & Multi-DAG (`OVERTURE` / `INFRA` / `ISO`)
<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[GLOBAL-ARC-52]`)
<!-- >>> [TARGET_RUNS_START] -->
- Mode audit récurrent d'intégrité infrastructure, Data Lake Silver & gouvernance Multi-DAG `v1.62` (lecture seule sur `data/in/drops/`, `data/in/overture/`, `data/datalake/`, `data/infra/`, `data/runs/OVERTURE_*`, `data/runs/INFRA_*`, `data/runs/ISO_*`, `config/ini/`, `config/csv/` (`26` CSV), `config/contracts/`, `core/utils/dag/`, `core/utils/execution/`, `docker-compose.yml` et `docs/v${VERSION}/` ; aucune modification des fichiers ni des données).
<!-- <<< [TARGET_RUNS_END] -->

## Contexte & Périmètre Dédié
- **Finalité** : Auditer périodiquement la santé physique, contractuelle et opérationnelle de la couche Silver Data Lake (`data/datalake/`, `2026-11-26`, `[GLOBAL-ARC-32]`), de l'infrastructure Valhalla/GTFS (`data/infra/`, tuiles Valhalla, caches incrémentaux `h3_res6_v1`, isochrones `Res 9`, baseline GTFS) ainsi que l'étanchéité des frontières entre les `3` DAGs enregistrés (`28` étapes : `3` `OVERTURE`, `5` `INFRA`, `20` `ISO`).
- **Complémentarité** :
  - `002_fix_performance_run_et_telemetrie.md` analyse les performances d'exécution des étapes analytiques ;
  - `011_fix_resilience_memoire_duckdb_et_concurrence.md` audite la gestion RAM/spill DuckDB ;
  - **Cette mission (`014_`) contrôle spécifiquement l'intégrité des artefacts `data/datalake/` et `data/infra/`, la cohérence des manifestes (`datalake_v1`, `overture_v1`, `infra_v3` / `h3_res6_v1`), la disponibilité Docker Valhalla et le respect des contrats *Fail-Fast* `OVERTURE -> ISO` et `INFRA -> ISO`.**

## Axes d'Audit (5 Volets)
1. **Immuabilité Bronze (`data/in/` `:ro`), Couche Silver (`data/datalake/`) & Hygiène Racine `data/` (`[GLOBAL-ARC-32]`)** :
   - Vérifier qu'aucun fichier compilé (`transit_baseline`, `valhalla_cache`), aucun fichier `.log` (`data/*.log`) et aucun répertoire obsolète (`data/tmp/`) ne subsiste dans `data/in/` ou à la racine `data/`.
   - Auditer l'immuabilité Bronze `:ro` de `data/in/drops/<YYYY-MM-DD>/{osm,gtfs}/` (ex. `2026-11-26`, `[REG-GEN-DAT-01]`) et `data/in/overture/` (`overture_v1`, `[REG-DL-03]`), la santé du socle Silver `data/datalake/active/` (`datalake_v1`, `make datalake-status`), la vacuité des anciens répertoires bruts purgés en `OM 121`, et le confinement strict du décompactage/élagage GTFS sous `data/infra/gtfs_patched/`.
2. **Cohérence des Manifestes & Empreintes Déterministes (`infra_v3` & layout cache `h3_res6_v1`)** :
   - Recalculer `compute_valhalla_graph_fingerprint(CONFIG)` (`tiles_hash`, `gtfs_bundle_hash`, `osm_sources_cfg.csv`, `gtfs_profiles_cfg.csv`, `BE + LU` actifs) et vérifier via `make infra-status`, `make infra-check` et `make infra-cache-status` l'alignement exact entre :
     - `data/infra/manifests/infra_manifest.json` ;
     - le symlink atomique `data/infra/valhalla_tiles/active -> <tiles_hash>` ;
     - `data/infra/valhalla_tiles/<tiles_hash>/valhalla_tiles_manifest.json` ;
     - `data/infra/valhalla_cache/<tiles_hash>/cache_manifest.json` (layout `h3_res6_v1`) ;
     - `data/infra/transit_baseline/<gtfs_bundle_hash>/transit_baseline_manifest.json`.
   - Détecter les répertoires `<old_tiles_hash>` ou `<old_gtfs_bundle_hash>` orphelins consommant de l'espace disque sous `data/infra/`.
3. **Santé & Isolation des Conteneurs Valhalla (`8002` / `8003`) & Verrous `fcntl.flock`** :
   - Vérifier la configuration `docker-compose.yml` (UID `1000:1000`, montage `:ro` sur `data/infra/valhalla_tiles/active`), l'absence de verrous bloqués (`.infra_swap.lock`, `.overture_swap.lock`, `.cache_write.lock`) et l'état de santé multimodal (`make infra-status` / sondes `/transit_available` et `/route` `[REG-VAL-06]`).
   - Contrôler la volumétrie et les taux de hit/miss des `4` caches partitionnés `H3 Res 6` (`h3_res6_v1` : `edges_res11_cache`, `macro_edges_res9_cache`, `transit_probes_res9_cache`, `valhalla_isochrones_res9`).
4. **Étanchéité des Frontières Contractuelles `OVERTURE -> ISO` & `INFRA -> ISO` (`[GLOBAL-ARC-14]`)** :
   - Vérifier que les garde-fous `pre_flight` (`overture_preflight_guard.py` / `make overture-check`, `infra_preflight_guard.py`, et `verify_active_footprint_preflight` / `make check-footprint` `I1..I9`) valident systématiquement les manifestes avant tout run `ISO_*` et qu'aucun skip ou fallback silencieux n'a été réintroduit dans `exec_ingest_overture_transit.py` ou `exec_valhalla_isochrone_mask.py`.
   - Inspecter les dernières capsules `data/runs/OVERTURE_*`, `data/runs/INFRA_*` et `data/runs/ISO_*` (télémétrie, contrats Parquet ZSTD/Z-Order, overrides namespacés `override/<PREFIX>_*_override.ini`).
5. **Extensibilité *N*-DAG & Alignement SSOT (`[GLOBAL-ARC-32]`, `[GLOBAL-ARC-52]`, `[REG-DL-03]`)** :
   - Vérifier la déclaration `[dags]` et les `5` INI globaux (`00_global.ini`, `00_infra_dag.ini`, `00_overture_dag.ini`, `01_global_routing_cube.ini`, `02_crossborder_perimeters.ini` sans clés `toi_*` statiques ni clés legacy purgées en `OM 121`, `26/26 CSV` avec colonne `enabled`), l'absence de branches binaires codées en dur dans `core/` et `tools/`, et la synchronisation des specs YAML (`GLOBAL_ARC_14`, `GLOBAL_ARC_32`, `GLOBAL_ARC_52`, `REG_DL_03`, `REG_VAL_06..12`, `REG_GTFS_01`).

## Livrable Attendu
Produire un rapport d'audit structuré `v1.62` comprenant :
1. Synthèse de santé `data/datalake/` (`datalake_v1`), `data/in/overture/` (`overture_v1`) et `data/infra/` (`infra_v3` / `h3_res6_v1` : tailles disque, `tiles_hash` & `gtfs_bundle_hash` actifs, statuts manifestes et conteneurs `8002`/`8003`).
2. Matrice de conformité des invariants (`data/in` `:ro`, `0` log racine `data/`, verrous `.infra_swap.lock`/`.overture_swap.lock`/`.cache_write.lock`, `make check-footprint` `I1..I9`, contrats Parquet `transit_baseline` & `valhalla_cache`).
3. Diagnostic des frontières `OVERTURE -> ISO` / `INFRA -> ISO` et des dernières capsules `OVERTURE_*` / `INFRA_*` / `ISO_*`.
4. Liste priorisée des écarts, purges disque recommandées ou corrections SSOT.

## Contraintes Non-Négociables
- **Audit pur en lecture seule** : ne modifier aucun fichier suivi dans Git ni aucun répertoire sous `data/`.
- **Respect strict des conventions `v${VERSION}`** (`[GLOBAL-ARC-14]`, `[GLOBAL-ARC-32]`, `[GLOBAL-ARC-52]`, `[REG-DL-03]`, `[REG-VAL-06]` à `[REG-VAL-12]`).
