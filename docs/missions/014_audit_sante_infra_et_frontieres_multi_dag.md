# docs/missions/014_audit_sante_infra_et_frontieres_multi_dag.md
# Mission 014 [READ_ONLY_PLAN] — Santé des Socles Amont (`data/infra/`, `overture_v2`) & Frontières Multi-DAG
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[GLOBAL-ARC-52]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule des socles `data/in/`, `data/infra/`, capsules `data/runs/<dag>/*`, configurations `config/` et frontières Multi-DAG en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->

## Intention & Périmètre Dédié
- **Finalité** : Auditer la santé physique, contractuelle et opérationnelle des socles amont (`data/in/drops/`, `data/in/overture/`, `data/infra/prepared/`, `data/infra/`) et l'étanchéité des frontières entre tous les DAGs enregistrés (`[GLOBAL-ARC-14]`, `[GLOBAL-ARC-32]`, `[GLOBAL-ARC-52]`, `[REG-DL-03]`, `[REG-GTFS-01]`, `[REG-VAL-06]`..`[REG-VAL-12]`, `[TOOL-DEVEX-10]`).
- **Frontières explicites** : Distinct de `002_fix_performance_run_et_telemetrie.md` (profilage de performances des runs analytiques) et de `011_fix_resilience_memoire_duckdb_et_concurrence.md` (résilience Zero-OOM, connexions/spill DuckDB).

## Axes d'Exploration Dynamiques (SSOT)
1. **Immuabilité Bronze, Socle Préparé `infra_prepared_v1` & Hygiène Racine `data/` (`[GLOBAL-ARC-32]`, `[REG-DL-03]`, `[TOOL-DEVEX-10]`)** :
   - Contrôler l'immuabilité Bronze (`data/in/` `:ro`, `data/in/drops/`, `data/in/overture/` contrat `overture_v2`), l'hygiène de la racine `data/`, le socle préparé `data/infra/prepared/` (`infra_prepared_v1`, `make infra-sources-status`, `make infra-audit`, `make sources-discover`, `make overture-schema-check`) et le confinement GTFS sous `data/infra/gtfs_patched/`.
2. **Manifestes, Empreintes Déterministes & Caches Partitionnés (`[REG-VAL-10]`, `[REG-VAL-11]`, `[REG-VAL-12]`)** :
   - Vérifier `compute_valhalla_graph_fingerprint` (`config/csv/osm_sources_cfg.csv`, `config/csv/gtfs_profiles_cfg.csv`) via `make infra-status`, `make infra-check`, `make infra-cache-status`, `make overture-status` et `make overture-check` : alignement de `data/infra/manifests/infra_manifest.json`, symlinks atomiques, caches partitionnés `H3 Res 6` et détection d'artefacts orphelins.
3. **Conteneurs Valhalla & Verrous POSIX `fcntl.flock` (`[REG-VAL-06]`)** :
   - Contrôler `docker-compose.yml`, les endpoints résolus dynamiquement depuis `config/ini/` (`valhalla_api_urls`), la santé multimodale et l'absence de verrous bloqués (`.infra_swap.lock`, `.overture_swap.lock`, `.cache_write.lock`).
4. **Étanchéité `OVERTURE -> ISO` / `INFRA -> ISO` & Extensibilité *N*-DAG (`[GLOBAL-ARC-14]`, `[GLOBAL-ARC-52]`)** :
   - Auditer `core/utils/dag/overture_preflight_guard.py`, `core/utils/dag/infra_preflight_guard.py`, `core/utils/config/ssot_footprint_preflight.py` (`make check-footprint`), `executors/exec_ingest_overture_transit.py` et `core/utils/execution/exec_valhalla_isochrone_mask.py`, ainsi que la résolution dynamique de `config/ini/global_dags.ini`, `config/ini/infra_dag.ini`, `config/ini/overture_dag.ini`, `config/ini/global_routing_cube.ini`, `config/ini/global_crossborder_perimeters.ini`, `config/ini/perimeters_toi.ini` et `config/csv/*_cfg.csv`.

## Règles de Découpage & Livrable
- **Mode strict `READ_ONLY_PLAN`** (`[TOOL-DEVEX-07]`) : `0` mutation Git, `0` exécution `make etl`, `0` mutation sous `data/`, respect des plafonds fractals de `config/ini/global_dags.ini` (`[fractal_limits]`).
- **Rapport & Manifeste** : Persister le bilan de santé infra/overture et la matrice Multi-DAG dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).
