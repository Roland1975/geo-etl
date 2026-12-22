# docs/missions/017_plan_medium_sante_infra_et_frontieres_multi_dag.md
# Mission 017 [READ_ONLY_PLAN] — Santé des Socles Amont (`data/infra/`, `overture_v3`, `data/pins/`, `data/pins/exports/commercial_v1_0`) & Frontières Multi-DAG
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer la santé physique, contractuelle et opérationnelle des socles amont et aval (`data/in/drops/`, `data/in/overture/` contrat `overture_v3`, `data/infra/prepared/` contrat `infra_prepared_v1`, `data/infra/` cache `h3_res6_v3` `5` tables, `data/pins/` `[TOOL-DEVEX-14]`, `data/pins/exports/commercial_v1_0` (`pin:commercial_v1_0`, `0` symlink actif legacy) `[REG-EXP-04]` `[TOOL-DEVEX-15]`) et l'étanchéité des frontières entre les `4` DAGs / `29` étapes actives (`7` `iso` dans `config/ini/global_dags.ini`, `9` `infra` `00/05/10/20/30/40/45/50/55` dans `config/ini/infra_dag.ini`, `9` `overture` `00/10/20/30/40/48/50/58/60` dans `config/ini/overture_dag.ini`, `4` `exports` `10/20/30/40` dans `config/ini/exports_dag.ini`), conformément à `AGENTS.md`, `docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`, `[GLOBAL-ARC-14]`, `[GLOBAL-ARC-32]`, `[GLOBAL-ARC-52]`, `[REG-DL-03]`, `[REG-GTFS-01]`, `[REG-VAL-06]`..`[REG-VAL-12]` et `[TOOL-DEVEX-10]`..`[TOOL-DEVEX-15]`.
- **Frontières explicites** : Distinct de `002_plan_medium_performance_run_et_telemetrie.md` (profilage de performances des runs analytiques) et de `014_plan_high_resilience_memoire_duckdb_et_concurrence.md` (résilience Zero-OOM, connexions/spill DuckDB).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make infra-sources-status && make infra-status && make infra-cache-status && make overture-status && make pins && make check-footprint && make audit-parquet-meta overture=active && make audit-parquet-meta dag=exports`.
- **Seuils bloquants `0 OVER` (`[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=350L`, `SQL<=120L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L` (`NEAR >= 85%` en vigie informative).
- **Critère d'arrêt fermé & report des cotes** : Croiser la sonde CLI, les manifestes actifs (`data/infra/manifests/infra_manifest.json`, `overture_v3`, `data/pins/`, `data/pins/exports/commercial_v1_0`), les `28` CSV SSOT et les `29` contrats Parquet ; n'ouvrir un garde ou outil que sur anomalie ou liste fermée ci-dessous, et reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, `0` mutation sous `data/`, respect strict des plafonds fractals `0 OVER` (`NEAR >= 85%` informatif, `config/ini/global_dags.ini`) et de `[OPS-VALHALLA-MEM]`.
- **Livrable** : le bilan de santé infra/overture/exports et la matrice Multi-DAG dans `${STEP_DIR}/final_report.md` (SSOT `auto_spawn_read_only_contract` : `config/agent_harness_contract.yaml`, `meta_prompt.yaml`, `docs/prompts/inv_plan.txt`).

## Pistes d'Exploration
1. **Immuabilité Bronze `overture_v3`, Socle Préparé `infra_prepared_v1` & Double Garde WKB (`[GLOBAL-ARC-32]`, `[REG-DL-03]`, `[TOOL-DEVEX-10]`, `[TOOL-DEVEX-11]`)** :
   - Contrôler l'immuabilité Bronze (`data/in/` `:ro`, `data/in/drops/`, `data/in/overture/` `overture_v3`), l'hygiène de `data/`, `data/infra/prepared/` (`infra_prepared_v1`, `make infra-sources-status`, `make infra-audit`, `make sources-discover`, `make overture-schema-check`), le confinement GTFS sous `data/infra/gtfs_patched/` et la double garde WKB O(1) via `make audit-parquet-meta overture=active` et `make audit-parquet-meta dag=exports`.
2. **Manifestes, Cache `5` Tables `h3_res6_v3`, Pins & Gouvernance `data/pins/exports/commercial_v1_0` (`[REG-VAL-11]`, `[REG-EXP-04]`, `[TOOL-DEVEX-14]`, `[TOOL-DEVEX-15]`)** :
   - Vérifier `compute_valhalla_graph_fingerprint`, `data/infra/manifests/infra_manifest.json`, les symlinks atomiques et `h3_res6_v3` `5` tables (`make infra-status`, `make infra-check offline=1`, `make infra-cache-status` `Stale_Hash`, `make overture-status`, `make overture-check`).
   - Auditer `data/pins/` (`make pins`, `core/utils/dag/pin_resolver.py`, `0` `[BROKEN_PIN]`), `data/pins/exports/commercial_v1_0` (`pin:commercial_v1_0`, `0` symlink actif legacy ; `core/utils/dag/exports_preflight_guard.py`, protection cascade `tools/clean_datalake.py`), `make cockpit` (`[TOOL-DEVEX-12]`, santé multi-DAG `tools/datalake_cockpit.py` et `tools/mixins/datalake_cockpit/mixin_cockpit_e2e_indexer.py` : indexation des `4` DAGs `overture`/`infra`/`iso`/`exports` sans `KeyError`) et `make reproduce-script` (`[TOOL-DEVEX-13]`).
3. **Cycle de Vie `[OPS-VALHALLA-MEM]`, Verrous POSIX & Étanchéité `4` DAGs / `29` Étapes (`[GLOBAL-ARC-14]`, `[GLOBAL-ARC-52]`)** :
   - Contrôler `docker-compose.yml`, la parité `VALHALLA_CONCURRENCY=14` / `mem_limit=20g` / `[engine.profiles].max_memory_global` par DAG (`overture=96GB`, `infra=44GB`, `iso=56GB`, `exports=44GB`), `make valhalla-restart` / `make valhalla-stop` / `make valhalla-start` (Valhalla OFF avant OVERTURE ou ISO v3) et l'absence de verrous bloqués (`.infra_swap.lock`, `.overture_swap.lock`, `.cache_write.lock`).
   - Auditer les gardes frontières `core/utils/dag/overture_v3_guard.py`, `core/utils/dag/infra_pillars_guard.py`, `core/utils/dag/exports_preflight_guard.py`, `core/utils/dag/overture_preflight_guard.py`, `core/utils/dag/infra_preflight_guard.py`, `core/utils/config/ssot_footprint_preflight.py`, ainsi que `config/ini/{global_dags,infra_dag,overture_dag,exports_dag}.ini` (`0` Run ID horodaté figé dans `config/ini/*.ini`, `parent_iso_run = pin:baseline_benelux_fr_de`, `collect_ini_hygiene_issues()`, sous contrainte `HANDS_OFF_INI`), `28` CSV SSOT et `29` contrats Parquet.

## Validation
- `git status --short && make budget && make infra-sources-status && make infra-status && make infra-cache-status && make overture-status && make pins && make check-footprint && make audit-parquet-meta overture=active && make audit-parquet-meta dag=exports`
- Vérifier la présence du bilan de santé des socles, de la matrice `4` DAGs / `29` étapes, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[GLOBAL-ARC-52]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule des socles `data/in/`, `data/infra/`, `data/pins/`, `data/pins/exports/commercial_v1_0`, capsules `data/runs/<dag>/*`, configurations `config/` et frontières Multi-DAG en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
