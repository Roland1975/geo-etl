# docs/missions/010_plan_medium_regles_reg_overture_et_entites.md
# Mission 010 [READ_ONLY_PLAN] — Audit des Règles Métier Overture, H3, Entités & Super Magnet (`REG-*` 1/3)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer la fidélité algorithmique, géométrique et statistique des `17` spécifications métier Overture, filtrage, H3 et Super Magnet (`docs/ssot/yaml/specs/reg/*.yaml` : `REG-DL-01`, `REG-DL-02`, `REG-DL-03`, `REG-FLT-DEDUP-01`, `REG-FLT-DEDUP-02`, `REG-FLT-GEO-01`, `REG-FLT-SEM-01`, `REG-GEN-GEO-01`, `REG-GEO-04`, `REG-H3-OVL-01`, `REG-H3-POLY-02`, `REG-H3-RES-01`, `REG-H3-SCH-01`, `REG-H3-SCH-03`, `REG-PLC-QUAL-01`, `REG-SUPER-01`, `REG-SUPER-02`) face aux `8` dossiers SQL dédiés, aux UDFs (`core/udfs/*.py`), aux contrats Parquet et à `tests/reg/{datalake,filtering,h3_contracts,ingest_and_divisions,super_entity,topology_and_wkb}/`.
- **Périmètre `overture_v3` & `8` Dossiers SQL** : DAG `overture_v3` (`9` étapes `00/10/20/30/40/48/50/58/60`), hiérarchie `L1..L5` (`config/csv/division_levels_cfg.csv`), filtrage/déduplication, indexation H3, Super Magnet Store Res 12, pyramide NMS et taxonomie Dual-Gate `brand_kind` (`7` valeurs dans `config/csv/brands_affluence_cfg.csv`) sur les `8` dossiers SQL : `overture_build_division_store`, `overture_build_road_network`, `overture_build_morphology_store`, `overture_build_habitable_origins`, `overture_build_routing_targets`, `overture_profile_territory_rules`, `build_daas_index_res12`, `build_pyramid_poles_nms`.
- **Frontières explicites** : Distinct de `011_plan_medium_regles_reg_valhalla_gtfs_et_wide.md` (`13` specs routage/GTFS/wide), de `012_plan_medium_regles_reg_exports_commerciaux.md` (`REG-EXP-01..04`) et de `005_plan_medium_qualite_donnees_et_rapports_metier.md`.

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make diff-brands-stratum && make audit-parquet-meta overture=active && make sql-probe stage=all`.
- **Seuils effectifs `0 NEAR` (`< 85%` de `[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=297L`, `SQL<=101L`, `TOOL<=212L`, `TEST<=212L`, `INI<=118L`, `YAML_SPEC<=38L`, `conftest<=50L`.
- **Critère d'arrêt fermé & report des cotes** : Confronter les `17` specs `reg/` listées et les `8` dossiers SQL aux résultats de la sonde CLI et n'ouvrir un fichier source/SQL/contrat que sur dérive détectée ; reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict de `[GLOBAL-ARC-28]` et des plafonds fractals `0 NEAR` (`config/ini/global_dags.ini`).
- **Livrable `AUTO_PLAN_MANIFEST` & checklist anti-pièges** : Persister la matrice d'écarts des `17` specs dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` conforme à `auto_spawn_read_only_contract` (`meta_prompt.yaml`) : `<= 12` fichiers hors `docs/` par sous-lot `WRITE_COMMIT`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, mention *"édition iso-lignes"* si `NL >= 80% MAXL`, `requires_etl_replay: true` strict (même sur `tools/`/`docs/`), `4` jetons `validation_cmd` (`make iso-activate`, `make etl`, `make capsule-inspect`, `compare=`), `0` directive lecture seule dans le bloc YAML et `0` chevron hors whitelist CLI (utiliser `{stage}`, `{slug}`).
- **Règle modèles enfants** : Déclarer `inv_model: "gemini-4-neon-high"` et `run_model: "gemini-4-neon-medium"` dans le manifeste si un sous-lot touche `core/sql/` ou un mixin `core/` à marge `< 10 L`.

## Pistes d'Exploration
1. **Socle `overture_v3`, Hiérarchie `L1..L5` & Halo Multi-Pays (`[REG-DL-01]`..`[REG-DL-03]`, `[REG-GEN-GEO-01]`)** :
   - Auditer le DAG `overture_v3` (`9` étapes `00..60`), les contours et bridges `L1..L5` (`config/csv/division_levels_cfg.csv`), la règle de tie-break `division_id ASC`, le halo transfrontalier et le catalogue `poi_brand_catalog_full` / CSV dérivés (`make audit-parquet-meta overture=active`).
2. **Filtrage, Déduplication, Topologie & Indexation H3 (`[REG-FLT-*]`, `[REG-GEO-04]`, `[REG-H3-*]`, `[REG-PLC-QUAL-01]`)** :
   - Contrôler le filtrage bi-niveau, l'anti-stacking points/polygones, la préservation des unités BOSA, le déterminisme des tableaux `BIGINT[]` H3 (`core/udfs/udfs_polygon_h3.py`, `core/udfs/udfs_polyfill_flat.py`) et la conformité des contrats Parquet H3.
3. **Super Magnet Store Res 12, Pyramide NMS & Dual-Gate `brand_kind` (`[REG-SUPER-01]`, `[REG-SUPER-02]`)** :
   - Auditer `build_daas_index_res12`, `build_pyramid_poles_nms`, la taxonomie Dual-Gate `brand_kind` (`7` valeurs `config/csv/brands_affluence_cfg.csv`, `make diff-brands-stratum`), les plans `EXPLAIN` des `8` dossiers SQL (`make sql-probe stage=all`) et les cas limites dans `tests/reg/{datalake,filtering,h3_contracts,ingest_and_divisions,super_entity,topology_and_wkb}/`.

## Validation
- `git status --short && make budget && make diff-brands-stratum && make audit-parquet-meta overture=active && make sql-probe stage=all`
- Vérifier la présence de la matrice d'écarts des `17` specs `reg/`, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make sql-probe`, `make schema-probe`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
