# docs/missions/014_audit_sante_infra_et_frontieres_multi_dag.md
# Mission 014 [READ_ONLY_PLAN] — Santé des Socles Amont (`data/infra/`, `overture_v3`, `infra_v3`) & Frontières Multi-DAG
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer la santé physique, contractuelle et opérationnelle des socles amont (`data/in/drops/`, `data/in/overture/`, `data/infra/prepared/`, `data/infra/`) et l'étanchéité des frontières entre les `3` DAGs enregistrés sur la topologie aplatie `25` étapes (`7` `iso` dans `config/ini/global_dags.ini` + `9` `infra` `40/45/50/55` dans `config/ini/infra_dag.ini` + `9` `overture` `48/50/58/60` dans `config/ini/overture_dag.ini`), conformément à `[GLOBAL-ARC-14]`, `[GLOBAL-ARC-32]`, `[GLOBAL-ARC-52]`, `[REG-DL-03]`, `[REG-GTFS-01]`, `[REG-VAL-06]`..`[REG-VAL-12]`, `[TOOL-DEVEX-10]` et `[TOOL-DEVEX-11]`.
- **Frontières explicites** : Distinct de `002_fix_performance_run_et_telemetrie.md` (profilage de performances des runs analytiques) et de `011_fix_resilience_memoire_duckdb_et_concurrence.md` (résilience Zero-OOM, connexions/spill DuckDB).

## Faits & Mesures
- **Sondes socles & caches V3** : Relever en lecture seule `make infra-sources-status`, `make infra-status`, `make infra-check`, `make infra-cache-status` (observabilité `5` tables `h3_res6_v3` et colonne `Stale_Hash`), `make overture-status`, `make overture-check`, `make check-footprint` et `make audit-parquet-meta overture=active` (`tools/audit_parquet_meta.py`).
- **Inventaire Multi-DAG** : Confrontation des manifestes actifs (`data/infra/manifests/infra_manifest.json`, `overture_v3` `derived/{divisions,profiles,morphology,routing}/`) avec `config/ini/global_dags.ini`, `config/ini/infra_dag.ini`, `config/ini/overture_dag.ini` et `config/csv/*_cfg.csv`.

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, `0` mutation sous `data/`, respect strict des plafonds fractals résolus depuis `config/ini/global_dags.ini` (`[fractal_limits]`) et de `[OPS-VALHALLA-MEM]`.
- **Livrable `AUTO_PLAN_MANIFEST`** : Persister le bilan de santé infra/overture et la matrice Multi-DAG dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques `<= 12` fichiers hors `docs/`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).

## Pistes d'Exploration
1. **Immuabilité Bronze `overture_v3`, Socle Préparé `infra_prepared_v1` & Double Garde WKB (`[GLOBAL-ARC-32]`, `[REG-DL-03]`, `[TOOL-DEVEX-10]`, `[TOOL-DEVEX-11]`)** :
   - Contrôler l'immuabilité Bronze (`data/in/` `:ro`, `data/in/drops/`, `data/in/overture/` contrat `overture_v3`), l'hygiène de la racine `data/`, le socle préparé `data/infra/prepared/` (`infra_prepared_v1`, `make infra-sources-status`, `make infra-audit`, `make sources-discover`, `make overture-schema-check`), le confinement GTFS sous `data/infra/gtfs_patched/` et la double garde WKB O(1) via `make audit-parquet-meta`.
2. **Manifestes, Cache `5` Tables `h3_res6_v3` & Observabilité `Stale_Hash` (`[REG-VAL-10]`, `[REG-VAL-11]`, `[REG-VAL-12]`)** :
   - Vérifier `compute_valhalla_graph_fingerprint` (`config/csv/osm_sources_cfg.csv`, `config/csv/gtfs_profiles_cfg.csv`), `data/infra/manifests/infra_manifest.json`, les symlinks atomiques et le cache `5` tables `h3_res6_v3` via `make infra-status`, `make infra-check`, `make infra-cache-status` (`Stale_Hash`, `tools/mixins/build_transit_baseline/mixin_infra_cache_admin.py`), `make infra-cache-purge` (`tools/mixins/build_transit_baseline/mixin_infra_cache_purge.py`), `make overture-status` et `make overture-check`.
3. **Cycle de Vie `[OPS-VALHALLA-MEM]`, Dual-Valhalla & Verrous POSIX (`[REG-VAL-06]`)** :
   - Contrôler `docker-compose.yml`, les endpoints `valhalla_api_urls`, le cycle de vie `make valhalla-restart` / `make valhalla-stop` / `make valhalla-start` (Valhalla OFF avant OVERTURE ou ISO v3) et l'absence de verrous bloqués (`.infra_swap.lock`, `.overture_swap.lock`, `.cache_write.lock`).
4. **Étanchéité `overture_v3 -> iso` / `infra_v3 -> iso` & Topologie `25` Étapes (`[GLOBAL-ARC-14]`, `[GLOBAL-ARC-52]`)** :
   - Auditer `core/utils/dag/overture_v3_guard.py`, `core/utils/dag/infra_pillars_guard.py`, `core/utils/dag/overture_preflight_guard.py`, `core/utils/dag/infra_preflight_guard.py`, `core/utils/config/ssot_footprint_preflight.py` (`make check-footprint`), `executors/exec_enrich_gtfs_layer_res12.py` et `core/utils/execution/exec_valhalla_isochrone_mask.py`, ainsi que `config/ini/global_dags.ini`, `config/ini/infra_dag.ini`, `config/ini/overture_dag.ini`, `config/ini/global_routing_cube.ini`, `config/ini/global_crossborder_perimeters.ini`, `config/ini/perimeters_toi.ini` et `config/csv/*_cfg.csv`.

## Validation
- `git status --short && make budget && make infra-status && make infra-cache-status && make overture-status && make audit-parquet-meta overture=active`
- Vérifier la présence du bilan de santé infra/overture, de la matrice Multi-DAG et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[GLOBAL-ARC-52]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule des socles `data/in/`, `data/infra/`, capsules `data/runs/<dag>/*`, configurations `config/` et frontières Multi-DAG en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
