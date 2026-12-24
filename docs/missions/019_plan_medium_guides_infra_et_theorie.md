# docs/missions/019_plan_medium_guides_infra_et_theorie.md
# Mission 019 [READ_ONLY_PLAN] — Audit & Synchronisation des Guides Infrastructure et Théorie (`docs/guides/{infra,theory}/`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer la fraîcheur, l'exactitude technique et la cohérence SSOT des guides d'infrastructure et de fondements théoriques (`docs/guides/infra/*.md`, `docs/guides/theory/*.md`) face à la topologie Multi-DAG dynamique (`config/ini/global_dags.ini`, `config/ini/{overture,infra,exports}_dag.ini`), à `overture_v3`, `infra_v3`, `h3_res6_v3`, Dual-Valhalla (`[OPS-VALHALLA-MEM]`, `[OPS-CONCURRENCY-GUARD]`), `[OPS-SENTINEL-ISO]`, `config/sources_catalog.yaml`, `docker-compose.yml` et à l'architecture `3` blocs `[GLOBAL-ARC-31]`.
- **Périmètre couvert** : `docs/guides/infra/bare_metal_and_dood.md`, `docs/guides/infra/concurrency_and_scale_up.md`, `docs/guides/infra/valhalla_and_gtfs_baseline.md`, `docs/guides/infra/referentiel_implementation_valhalla_3_5_et_gtfs.md`, `docs/guides/infra/dag_overture_et_promotion_atomique.md`, `docs/guides/infra/activation_multi_pays_transfrontaliere.md`, `docs/guides/theory/glossaire_acronymes.md`, `docs/guides/theory/hypercube_4_axes_6_modalites.md`, `docs/guides/theory/bijections_partitions_et_parcimonie.md`.
- **Frontières explicites** : Distinct de `020_plan_medium_guides_ssot_csv.md` (`ssot_csv/`), `021_plan_medium_guides_pipeline_iso.md` (`pipeline_iso/`), `022_plan_high_guides_qa_et_exports_commerciaux.md` (`qa_and_exports/`), `023_plan_medium_guides_devex_batch_et_cockpit.md` (`devex_batch/`) et `024_read_medium_audit_couverture_et_fraicheur_guides.md` (diagnostic transversal sans spawn).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make audit-workspace && make infra-status && make overture-status`.
- **Verrou CI fractal strict (`[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini` & `tests/tool/devex_cli/test_TOOL_DEVEX_06_capsule_forensics_and_sql_probe.py`)** : `PROD<=350L`, `SQL<=120L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L` ; exigence CI `all(r[6] == "OK")` imposant un statut `OK` sur `100 %` des fichiers audités (aucun fichier `OVER` ni en zone `NEAR >= 85%`).
- **Critère d'arrêt fermé & report des cotes** : Croiser dynamiquement `docs/guides/infra/*.md` et `docs/guides/theory/*.md` avec `config/ini/global_dags.ini`, `config/ini/{overture,infra,exports}_dag.ini`, `config/sources_catalog.yaml`, `docker-compose.yml`, `config/agent_harness_contract.yaml` et `meta_prompt.yaml` ; reporter les constats et cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict du layout `docs/guides/{category}/{slug}.md` (`snake_case`, `0` fichier à plat, `[GLOBAL-ARC-30]`), de la frontière `3` blocs `[GLOBAL-ARC-31]` (`workspace_targets` dans `config/agent_harness_contract.yaml`, `forbidden_git_prefixes: ["modules/", "orchestrator/"]`, renvoi vers `orchestrator/docs/CUTOVER_RUNBOOK.md`) et du verrou CI fractal strict `all(r[6] == "OK")` (statut `OK` sur `100 %` des fichiers audités, aucun fichier `OVER` ni en zone `NEAR >= 85%`).
- **Livrable** : la matrice de fraîcheur et d'écarts des guides `docs/guides/infra/*.md` & `docs/guides/theory/*.md` dans `${STEP_DIR}/final_report.md` (SSOT `auto_spawn_read_only_contract` : `config/agent_harness_contract.yaml`, `meta_prompt.yaml`, `docs/prompts/inv_plan.txt`).

## Pistes d'Exploration
1. **Socle Matériel, Dual-Valhalla, GTFS & Concurrence (`docs/guides/infra/`)** :
   - Confronter `bare_metal_and_dood.md`, `concurrency_and_scale_up.md`, `valhalla_and_gtfs_baseline.md` et `referentiel_implementation_valhalla_3_5_et_gtfs.md` à `docker-compose.yml`, Valhalla 3.5.1, `[OPS-VALHALLA-MEM]` (`make valhalla-restart`, `make valhalla-stop`, `make valhalla-start`), `[OPS-CONCURRENCY-GUARD]` (`2x14`, `VALHALLA_CONCURRENCY=14`, `mem_limit=20g`, `valhalla_io_workers=28`, `pillars_memory_limit_gb=44`, `probes_memory_limit_gb=16`, `h3_res6_wave_size=64`, `MALLOC_ARENA_MAX=4`, `mjolnir.max_cache_size=2147483648`), `telemetry_heartbeats` `33` col., profils `*_aggressive` (`overture_aggressive=96GB`, `infra_aggressive=44GB`, `iso_aggressive=56GB`, `exports_aggressive=44GB`), `h3_res6_v3`, purge *"Future 3rd DAG"* et références `Stage 35`/`36`, ajout des services `geo-sandbox` et `isfyou-builder` (`docker-compose.yml`) dans `bare_metal_and_dood.md`, et `config/sources_catalog.yaml`.
2. **DAGs `overture` / `infra`, Promotion Atomique & Activation Multi-Pays (`docs/guides/infra/`)** :
   - Vérifier `dag_overture_et_promotion_atomique.md` et `activation_multi_pays_transfrontaliere.md` face à `overture_v3`, `infra_v3`, `h3_res6_v3`, la double sentinelle `[OPS-SENTINEL-ISO]` (`brussels_ring2_res6` + `westhoek_rural_ring1_res6`), `make pins`, `config/ini/{overture,infra,exports}_dag.ini`, `config/ini/global_dags.ini`, `config/csv/perimeters_toi_cfg.csv` et les commandes `make overture-activate`, `make infra-activate`, `make iso-activate`.
3. **Fondements Théoriques, Glossaire & Vocabulaire SSOT (`docs/guides/theory/`)** :
   - Auditer `glossaire_acronymes.md`, `hypercube_4_axes_6_modalites.md` et `bijections_partitions_et_parcimonie.md` pour l'alignement terminologique et dynamique sur `HEAD` : `OGC:CRS84`, `overture_v3`, `infra_v3`, `h3_res6_v3`, `TEST<=300L`, `EXPORTS`/Datarade, `data/pins/` & patch releases `vX.XX.YY` / `make common-export` (`[TOOL-DEVEX-14]`), `data/ssot/` & `make ssot-publish` (`[TOOL-DEVEX-17]`), `make status` (`tools/live_status.py` `[TOOL-DEVEX-09]`), architecture `3` blocs `[GLOBAL-ARC-31]` (`workspace_targets`, `forbidden_git_prefixes: ["modules/", "orchestrator/"]`, renvoi vers `orchestrator/docs/CUTOVER_RUNBOOK.md`) et `0` référence legacy ou compteur figé obsolète.

## Validation
- `git status --short && make budget && make audit-workspace`
- Vérifier la présence de la matrice d'audit dynamique de `docs/guides/infra/*.md` & `docs/guides/theory/*.md`, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[GLOBAL-ARC-30]`, `[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make audit-workspace`, `make infra-status`, `make overture-status`, `make capsule-inspect`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des commandes de validation dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
