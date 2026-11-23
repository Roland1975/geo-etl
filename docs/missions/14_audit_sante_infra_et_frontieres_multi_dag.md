# docs/missions/14_audit_sante_infra_et_frontieres_multi_dag.md
# Mission 14 [READ_ONLY] — Santé de l'Infrastructure (`data/infra`), Multi-DAG (`INFRA` / `ISO`) & Frontières Contractuelles
<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[GLOBAL-ARC-52]`)
<!-- >>> [TARGET_RUNS_START] -->
- Mode audit récurrent d'intégrité infrastructure & gouvernance Multi-DAG (lecture seule sur `data/in/`, `data/infra/`, `data/runs/INFRA_*`, `data/runs/ISO_*`, `config/ini/`, `config/contracts/`, `core/utils/dag/`, `core/utils/execution/`, `docker-compose.yml` et `docs/v${VERSION}/` ; aucune modification des fichiers ni des données).
<!-- <<< [TARGET_RUNS_END] -->

## Contexte & Périmètre Dédié
- **Finalité** : Auditer périodiquement la santé physique, contractuelle et opérationnelle de la couche d'infrastructure (`data/infra/`, tuiles Valhalla, caches incrémentaux, isochrones `Res 9`, baseline GTFS) ainsi que l'étanchéité de la frontière entre les DAGs enregistrés (`INFRA_*`, `ISO_*`, et futur `OVERTURE_*`).
- **Complémentarité** :
  - `02_audit_performance_run_et_telemetrie.md` analyse les performances d'exécution des étapes analytiques ;
  - `11_audit_resilience_memoire_duckdb_et_concurrence.md` audite la gestion RAM/spill DuckDB ;
  - **Cette mission (`14_`) contrôle spécifiquement l'intégrité des artefacts `data/infra/`, la cohérence des manifestes et `graph_hash`, la disponibilité Docker Valhalla et le respect du contrat *Fail-Fast* `INFRA -> ISO`.**

## Axes d'Audit (5 Volets)
1. **Immuabilité Bronze (`data/in/` `:ro`) & Hygiène Racine `data/`** :
   - Vérifier qu'aucun fichier compilé (`transit_baseline`, `valhalla_cache`), aucun fichier `.log` (`data/*.log`) et aucun répertoire obsolète (`data/tmp/`) ne subsiste dans `data/in/` ou à la racine `data/`.
   - Contrôler que les sources GTFS brutes sous `data/in/gtfs/` n'ont subi aucune mutation in-place (`[REG-GEN-DAT-01]`) et que tout décompactage/élagage réside exclusivement sous `data/infra/gtfs_patched/`.
2. **Cohérence des Manifestes & du `graph_hash` Déterministe (`infra_v2`)** :
   - Recalculer `compute_valhalla_graph_fingerprint(CONFIG)` et vérifier l'alignement exact entre :
     - `data/infra/manifests/infra_manifest.json` ;
     - le symlink atomique `data/infra/valhalla_tiles/active -> <graph_hash>` ;
     - `data/infra/valhalla_tiles/<graph_hash>/valhalla_tiles_manifest.json` ;
     - `data/infra/valhalla_cache/<graph_hash>/cache_manifest.json` ;
     - `data/infra/transit_baseline/<gtfs_release>/transit_baseline_manifest.json`.
   - Détecter les répertoires `<old_graph_hash>` orphelins consommant de l'espace disque sous `data/infra/valhalla_tiles/` ou `data/infra/valhalla_cache/`.
3. **Santé & Isolation des Conteneurs Valhalla (`8002` / `8003`) & Verrous `fcntl.flock`** :
   - Vérifier la configuration `docker-compose.yml` (UID `1000:1000`, montage `:ro` sur `data/infra/valhalla_tiles/active`), l'absence de verrous bloqués (`.infra_swap.lock`, `.cache_write.lock`) et l'état de santé multimodal (`make infra-status` / sondes `/transit_available` et `/route` `[REG-VAL-06]`).
   - Contrôler la volumétrie et les taux de hit/miss des 4 Parquets de cache (`edges_res11_cache`, `macro_edges_res9_cache`, `transit_probes_res9_cache`, `valhalla_isochrones_res9`).
4. **Étanchéité de la Frontière Contractuelle `INFRA -> ISO` (`[GLOBAL-ARC-14]`)** :
   - Vérifier que le garde-fou `pre_flight` (`infra_preflight_guard.py`) valide systématiquement `infra_manifest.json` avant tout run `ISO_*` et qu'aucun skip ou fallback silencieux n'a été réintroduit dans `exec_ingest_overture_transit.py` ou `exec_valhalla_isochrone_mask.py`.
   - Inspecter la dernière capsule `data/runs/INFRA_*` et la dernière capsule `data/runs/ISO_*` (télémétrie, contrats Parquet ZSTD/Z-Order, overrides namespacés `override/<PREFIX>_*_override.ini`).
5. **Extensibilité *N*-DAG & Alignement SSOT (`[GLOBAL-ARC-52]`)** :
   - Vérifier la déclaration `[dags]` dans `config/ini/00_global.ini`, l'absence de branches binaires codées en dur (`ISO` vs `INFRA`) dans `core/` et `tools/`, et la synchronisation des specs YAML (`GLOBAL_ARC_14`, `GLOBAL_ARC_52`, `REG_VAL_06..12`, `REG_GTFS_01`).

## Livrable Attendu
Produire un rapport d'audit structuré comprenant :
1. Synthèse de santé `data/infra/` (tailles disque, `graph_hash` actif, statuts manifestes et conteneurs `8002`/`8003`).
2. Matrice de conformité des invariants (`data/in` `:ro`, `0` log racine `data/`, verrous `flock`, contrats Parquet `transit_baseline` & `valhalla_cache`).
3. Diagnostic de la frontière `INFRA -> ISO` et des dernières capsules `INFRA_*` / `ISO_*`.
4. Liste priorisée des écarts, purges disque recommandées (`old_graph_hash`) ou corrections SSOT.

## Contraintes Non-Négociables
- **Audit pur en lecture seule** : ne modifier aucun fichier suivi dans Git ni aucun répertoire sous `data/`.
- **Respect strict des conventions `v${VERSION}`** (`[GLOBAL-ARC-14]`, `[GLOBAL-ARC-52]`, `[REG-VAL-06]` à `[REG-VAL-12]`).
