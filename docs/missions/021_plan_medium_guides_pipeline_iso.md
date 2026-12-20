# docs/missions/021_plan_medium_guides_pipeline_iso.md
# Mission 021 [READ_ONLY_PLAN] — Audit & Synchronisation des Guides Pipeline ISO (`docs/guides/pipeline_iso/`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer la fidélité technique et l'alignement SSOT des `8` guides `docs/guides/pipeline_iso/` face aux `7` étapes `iso` v3 (`0` appel HTTP Valhalla), aux `17` dossiers SQL (`core/sql/`), aux `29` contrats Parquet (`config/contracts/contract_*.yaml`), au Stage 52 (`core/mixins/build_wide_feature_table_res12/mixin_wide_res12_radial_offset.py`, `mixin_wide_res12_blind_spots.py`, `mixin_wide_res12_svg_report.py`) et aux audits ASCII/SVG d'angles morts.
- **Périmètre couvert** : `docs/guides/pipeline_iso/grille_h3_et_parquet_1nf.md`, `docs/guides/pipeline_iso/scoring_ring3_et_election_nms.md`, `docs/guides/pipeline_iso/cibles_0d_1d_2d_et_variante_b.md`, `docs/guides/pipeline_iso/mutualisation_et_routage_valhalla.md`, `docs/guides/pipeline_iso/retropropagation_res12_et_plafonds.md`, `docs/guides/pipeline_iso/matrice_centralite_75_colonnes.md`, `docs/guides/pipeline_iso/quatre_familles_de_ratios.md`, `docs/guides/pipeline_iso/tables_larges_isochrones_sql.md`.
- **Frontières explicites** : Distinct de `011_plan_medium_regles_reg_valhalla_gtfs_et_wide.md` (audit des règles Valhalla/GTFS/Wide ISO), de `019_plan_medium_guides_infra_et_theorie.md`, `020_plan_medium_guides_ssot_csv.md`, `022_plan_high_guides_qa_et_exports_commerciaux.md`, `023_plan_medium_guides_devex_batch_et_cockpit.md` et `024_read_medium_audit_couverture_et_fraicheur_guides.md`.

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make audit-workspace && make audit-parquet-meta dag=iso`.
- **Seuils bloquants `0 OVER` (`[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=350L`, `SQL<=120L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L` (`NEAR >= 85%` en vigie informative).
- **Critère d'arrêt fermé & report des cotes** : Croiser les `8` guides `docs/guides/pipeline_iso/` avec `config/ini/global_dags.ini`, `config/contracts/contract_*.yaml`, `core/sql/` et `core/mixins/build_wide_feature_table_res12/*.py` ; reporter les constats et cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict du layout `docs/guides/{category}/{slug}.md` (`[GLOBAL-ARC-30]`), des contrats `OGC:CRS84` (`0` WKB sur Res 12) et des plafonds fractals `0 OVER` (`NEAR >= 85%` informatif).
- **Livrable** : la matrice d'alignement des `8` guides `pipeline_iso/` face aux `7` étapes ISO v3 dans `${STEP_DIR}/final_report.md` (SSOT `auto_spawn_read_only_contract` : `config/agent_harness_contract.yaml`, `meta_prompt.yaml`, `docs/prompts/inv_plan.txt`).

## Pistes d'Exploration
1. **Grille H3, Contrats 1NF, Scoring NMS & Cibles 0D/1D/2D (`docs/guides/pipeline_iso/`)** :
   - Confronter `grille_h3_et_parquet_1nf.md`, `scoring_ring3_et_election_nms.md` et `cibles_0d_1d_2d_et_variante_b.md` aux contrats `config/contracts/contract_*.yaml`, à `h3_res6_v3`, aux `17` dossiers SQL sous `core/sql/` et aux règles `overture_v3` / `infra_v3`.
2. **Mutualisation Valhalla V3, Rétropropagation Res 12 & Pivot 75 Colonnes** :
   - Auditer `mutualisation_et_routage_valhalla.md`, `retropropagation_res12_et_plafonds.md`, `matrice_centralite_75_colonnes.md` et `quatre_familles_de_ratios.md` face à l'architecture ISO v3 (`0` appel HTTP Valhalla en ISO, S37 SEMI JOIN `r11_parents`, cap `slug_rk<=quota`, S38 `QUANTILE_CONT`, `core/sql/backprop_tt_edges_res12/02_backprop_res12_edges.sql`).
3. **Tables Larges Isochrones Stage 52, Offsets Radiaux & Angles Morts** :
   - Vérifier `tables_larges_isochrones_sql.md` face à `core/mixins/build_wide_feature_table_res12/mixin_wide_res12_radial_offset.py` (`6` secteurs, `max_delta=90s`, `np.maximum` R10->R7), `core/mixins/build_wide_feature_table_res12/mixin_wide_res12_blind_spots.py` et `core/mixins/build_wide_feature_table_res12/mixin_wide_res12_svg_report.py`.

## Validation
- `git status --short && make budget && make audit-workspace`
- Vérifier la présence de la matrice d'alignement des `8` guides `pipeline_iso/`, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[GLOBAL-ARC-30]`, `[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make audit-workspace`, `make capsule-inspect`, `make schema-probe`, `make capsule-audit`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des commandes de validation dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
