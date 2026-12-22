# docs/missions/019_plan_medium_guides_infra_et_theorie.md
# Mission 019 [READ_ONLY_PLAN] — Audit & Synchronisation des Guides Infrastructure et Théorie (`docs/guides/{infra,theory}/`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer la fraîcheur, l'exactitude technique et la cohérence SSOT des `9` guides d'infrastructure et de fondements théoriques (`docs/guides/infra/` : `6` guides ; `docs/guides/theory/` : `3` guides) face aux DAGs `overture` (`9` étapes) et `infra` (`9` étapes), à `overture_v3`, `infra_v3`, `h3_res6_v3`, Dual-Valhalla (`[OPS-VALHALLA-MEM]`, `[OPS-CONCURRENCY-GUARD]`), `[OPS-SENTINEL-ISO]`, `config/sources_catalog.yaml` et `docker-compose.yml`.
- **Périmètre couvert** : `docs/guides/infra/bare_metal_and_dood.md`, `docs/guides/infra/concurrency_and_scale_up.md`, `docs/guides/infra/valhalla_and_gtfs_baseline.md`, `docs/guides/infra/referentiel_implementation_valhalla_3_5_et_gtfs.md`, `docs/guides/infra/dag_overture_et_promotion_atomique.md`, `docs/guides/infra/activation_multi_pays_transfrontaliere.md`, `docs/guides/theory/glossaire_acronymes.md`, `docs/guides/theory/hypercube_4_axes_6_modalites.md`, `docs/guides/theory/bijections_partitions_et_parcimonie.md`.
- **Frontières explicites** : Distinct de `020_plan_medium_guides_ssot_csv.md` (`ssot_csv/`), `021_plan_medium_guides_pipeline_iso.md` (`pipeline_iso/`), `022_plan_high_guides_qa_et_exports_commerciaux.md` (`qa_and_exports/`), `023_plan_medium_guides_devex_batch_et_cockpit.md` (`devex_batch/`) et `024_read_medium_audit_couverture_et_fraicheur_guides.md` (diagnostic transversal sans spawn).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make audit-workspace && make infra-status && make overture-status`.
- **Seuils bloquants `0 OVER` (`[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=350L`, `SQL<=120L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L` (`NEAR >= 85%` en vigie informative).
- **Critère d'arrêt fermé & report des cotes** : Croiser les `9` guides ciblés avec `config/ini/overture_dag.ini`, `config/ini/infra_dag.ini`, `config/sources_catalog.yaml`, `docker-compose.yml` et `meta_prompt.yaml` ; reporter les constats et cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict du layout `docs/guides/{category}/{slug}.md` (`snake_case`, `0` fichier à plat, `[GLOBAL-ARC-30]`) et des plafonds fractals `0 OVER` (`NEAR >= 85%` informatif).
- **Livrable** : la matrice de fraîcheur et d'écarts des `9` guides `infra/` & `theory/` dans `${STEP_DIR}/final_report.md` (SSOT `auto_spawn_read_only_contract` : `config/agent_harness_contract.yaml`, `meta_prompt.yaml`, `docs/prompts/inv_plan.txt`).

## Pistes d'Exploration
1. **Socle Matériel, Dual-Valhalla, GTFS & Concurrence (`docs/guides/infra/`)** :
   - Confronter `bare_metal_and_dood.md`, `concurrency_and_scale_up.md`, `valhalla_and_gtfs_baseline.md` et `referentiel_implementation_valhalla_3_5_et_gtfs.md` à `docker-compose.yml`, Valhalla 3.5.1, `[OPS-VALHALLA-MEM]` (`make valhalla-restart`, `make valhalla-stop`, `make valhalla-start`), `[OPS-CONCURRENCY-GUARD]` (`2x14` workers (`VALHALLA_CONCURRENCY=14`, `mem_limit=20g`), `wave=64`, `pillars_memory_limit_gb=44`), `[OPS-SENTINEL-ISO]` et `config/sources_catalog.yaml`.
2. **DAG Overture (`9` étapes), DAG Infra (`9` étapes) & Activation Multi-Pays (`docs/guides/infra/`)** :
   - Vérifier `dag_overture_et_promotion_atomique.md` et `activation_multi_pays_transfrontaliere.md` face à `overture_v3`, `infra_v3`, `h3_res6_v3`, `config/ini/overture_dag.ini`, `config/ini/infra_dag.ini`, `config/csv/perimeters_toi_cfg.csv` et les commandes `make overture-activate`, `make infra-activate`, `make iso-activate`.
3. **Fondements Théoriques, Glossaire & Vocabulaire SSOT (`docs/guides/theory/`)** :
   - Auditer `glossaire_acronymes.md`, `hypercube_4_axes_6_modalites.md` et `bijections_partitions_et_parcimonie.md` pour l'alignement terminologique (`OGC:CRS84`, `overture_v3`, `infra_v3`, `h3_res6_v3`, `data/pins/`, `0` référence legacy ou compteur obsolète).

## Validation
- `git status --short && make budget && make audit-workspace`
- Vérifier la présence de la matrice d'audit des `9` guides `infra/` & `theory/`, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[GLOBAL-ARC-30]`, `[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make audit-workspace`, `make infra-status`, `make overture-status`, `make capsule-inspect`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des commandes de validation dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
