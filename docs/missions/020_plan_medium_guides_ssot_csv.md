# docs/missions/020_plan_medium_guides_ssot_csv.md
# Mission 020 [READ_ONLY_PLAN] — Audit & Synchronisation des Guides SSOT CSV (`docs/guides/ssot_csv/`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer l'exhaustivité, la parité FK et l'actualité des `7` guides `docs/guides/ssot_csv/` face aux `28` fichiers CSV SSOT (`config/csv/*_cfg.csv`), en couvrant explicitement la lacune documentaire des `3` CSV commerciaux (`config/csv/commercial_territories_cfg.csv`, `config/csv/commercial_portal_routing_cfg.csv`, `config/csv/commercial_columns_cfg.csv`), le chargeur `core/utils/config/exports_catalog_loader.py` et l'auditeur `tools/mixins/audit_workspace/mixin_csv_sovereignty_auditor.py`.
- **Périmètre couvert** : `docs/guides/ssot_csv/cartographie_globale_des_csv.md`, `docs/guides/ssot_csv/csv_routing_tuples_cfg.md`, `docs/guides/ssot_csv/csv_wide_isochrone_tuples_cfg.md`, `docs/guides/ssot_csv/csv_pyramid_strata_nms_cfg.md`, `docs/guides/ssot_csv/csv_wide_daas_kpis_cfg.md`, `docs/guides/ssot_csv/csv_road_magnets_et_nuisances.md`, `docs/guides/ssot_csv/csv_brands_affluence_et_referentiels.md`.
- **Frontières explicites** : Distinct de `003_plan_medium_alignement_ssot_ast_et_cfg.md` (bijection code/INI/CSV), de `019_plan_medium_guides_infra_et_theorie.md`, `021_plan_medium_guides_pipeline_iso.md`, `022_plan_high_guides_qa_et_exports_commerciaux.md`, `023_plan_medium_guides_devex_batch_et_cockpit.md` et `024_read_medium_audit_couverture_et_fraicheur_guides.md`.

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make audit-workspace && make check-footprint`.
- **Seuils bloquants `0 OVER` (`[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=350L`, `SQL<=120L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L` (`NEAR >= 85%` en vigie informative).
- **Critère d'arrêt fermé & report des cotes** : Croiser les `7` guides `docs/guides/ssot_csv/` avec les `28` CSV `config/csv/*_cfg.csv`, `tools/mixins/audit_workspace/mixin_csv_sovereignty_auditor.py`, `core/utils/config/ssot_footprint_resolver.py` et `core/utils/config/exports_catalog_loader.py` ; reporter les constats et cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict des sentinelles canoniques (`NONE`/`*`/`INHERIT`/`ALL_DAY`), du layout `docs/guides/{category}/{slug}.md` (`[GLOBAL-ARC-30]`) et des plafonds fractals `0 OVER` (`NEAR >= 85%` informatif).
- **Livrable** : la matrice de couverture des `28` CSV SSOT par les `7` guides `ssot_csv/` dans `${STEP_DIR}/final_report.md` (SSOT `auto_spawn_read_only_contract` : `config/agent_harness_contract.yaml`, `meta_prompt.yaml`, `docs/prompts/inv_plan.txt`).

## Pistes d'Exploration
1. **Cartographie Globale & Lacune des `3` CSV Commerciaux (`25` historique vs `28` SSOT)** :
   - Auditer `docs/guides/ssot_csv/cartographie_globale_des_csv.md` face aux `28` CSV SSOT réels sur disque : vérifier l'intégration des `3` CSV commerciaux (`config/csv/commercial_territories_cfg.csv`, `config/csv/commercial_portal_routing_cfg.csv`, `config/csv/commercial_columns_cfg.csv`), la traçabilité vers `core/utils/config/exports_catalog_loader.py` et la mise à jour des compteurs historiques `25` -> `28` CSV.
2. **Parité Colonnes, Clés Primaires, Graphe FK & Sentinelles (`[GLOBAL-ARC-30]`)** :
   - Confronter `csv_routing_tuples_cfg.md`, `csv_wide_isochrone_tuples_cfg.md`, `csv_pyramid_strata_nms_cfg.md`, `csv_wide_daas_kpis_cfg.md`, `csv_road_magnets_et_nuisances.md` et `csv_brands_affluence_et_referentiels.md` à `tools/mixins/audit_workspace/mixin_csv_sovereignty_auditor.py`, `core/utils/config/ssot_footprint_resolver.py` et aux en-têtes réels des `config/csv/*_cfg.csv`.
3. **Traçabilité `brands_affluence_cfg.csv`, `perimeters_toi_cfg.csv` & Référentiels** :
   - Vérifier la documentation des `7` `brand_kind`, de `fallback_category` (`_FK_TRACEABILITY_COLS`), des sentinelles canoniques (`*` sur `building_3d_rules_cfg.csv`), des zones linguistiques `language_zone` et des `30` BBOX `perimeters_toi_cfg.csv`.

## Validation
- `git status --short && make budget && make audit-workspace && make check-footprint`
- Vérifier la présence de la matrice `7` guides <-> `28` CSV SSOT, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[GLOBAL-ARC-30]`, `[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make audit-workspace`, `make check-footprint`, `make impact`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des commandes de validation dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
