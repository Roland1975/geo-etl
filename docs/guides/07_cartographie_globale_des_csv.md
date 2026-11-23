# docs/guides/07_cartographie_globale_des_csv.md

# Cartographie Globale des 16 CSV SSOT : Schémas, Jointures Inter-Étapes & Garde-Fous Multi-DAG (`v1.61`)

Ce guide dresse l'inventaire exhaustif des **16 tables de configuration paramétrique `config/csv/*_cfg.csv`** qui pilotent le pipeline Multi-DAG `GEO-ETL v1.61` (`25` étapes au total : `20` étapes `ISO` + `5` étapes `INFRA`, réparties en `13` tables métier `ISO` + `3` référentiels GTFS/Valhalla consommés par `INFRA` et `ISO`). Il documente leurs schémas exacts, leurs clés `.ini`, le graphe de leurs jointures SQL, leur projection dans l'Hypercube `4 Axes × 6 Modalités` et les mécanismes de surcharge non-destructive Time Capsule.

---

## 1. Tableau Maître des 16 Fichiers `config/csv/*_cfg.csv`

Chaque fichier CSV porte un en-tête à 1 ligne (`# config/csv/<nom>.csv`), un dictionnaire documentaire en anglais (`# [BUSINESS RULES & ENUMS DICTIONARY]`), une ligne d'en-tête CSV dont la première colonne (`col[0]`) constitue la clé primaire immuable, et des colonnes de traçabilité (`contract_ref`, `code_entrypoint`) auditées statiquement par `tools/audit_workspace.py`.

| # | Fichier CSV (`config/csv/`) | `rows` (Données) | `cols` | Clé Primaire (`col[0]`) | Liste Complète des Colonnes (`col[0] .. col[N-1]`) | Clé(s) `.ini` Associée(s) | Étape(s) DAG Consommatrice(s) | Contrat YAML Cible (`contract_ref`) | Module Python (`code_entrypoint`) |
| :---: | :--- | :---: | :---: | :--- | :--- | :--- | :--- | :--- | :--- |
| **`01`** | `ingest_overture_transit_cfg.csv` | **`10`** | `13` | `schema_key` | `schema_key, theme, type, source_kind, enabled, cardinality, geom_norm_rule, bbox_clip_rule, hygiene_rule_enum, filter_in_dim1, filter_in_dim2, contract_ref, code_entrypoint` | `ingest_overture_transit.schemas_cfg_csv` | `00` (`ingest_overture_transit`) | `config/contracts/ingest_overture_transit/01..10_*.yaml` | `core/logic_ingest_overture_transit.py` |
| **`02`** | `build_entity_store_cfg.csv` | **`8`** | `11` | `schema_key` | `schema_key, theme, type, enabled, expected_multi_geom, h3_index_strategy, simplify_tol_m, min_polygon_area_m2, segmentize_step_m, contract_ref, code_entrypoint` | `build_entity_store.entity_cfg_csv`, `build_entity_clipped_store.entity_cfg_csv` | `10` (`build_entity_store`), `11` (`build_entity_clipped_store`) | `config/contracts/contract_build_entity_store.yaml` (+ `clipped_store`) | `core/logic_build_entity_store.py` |
| **`03`** | `filter_entity_store_cfg.csv` | **`8`** | `16` | `schema_key` | `schema_key, theme, type, enabled, filter_in_dim1, preserve_dim2, allow_null_dim1, min_confidence, low_min_confidence, low_conf_categories_pipe, rescue_null_dim1_via_brands, dedup_points_h3_res, exclude_dim2_pipe, allowed_dim1_pipe, contract_ref, code_entrypoint` | `filter_entity_store.filter_cfg_csv` | `12` (`filter_entity_store`) | `config/contracts/contract_build_entity_store.yaml` | `core/logic_filter_entity_store.py` |
| **`04`** | `division_levels_cfg.csv` | **`11`** | `12` | `rule_id` | `rule_id, region_scope, hierarchy_level, level_slug, output_filename, overture_subtypes_pipe, parent_subtypes_pipe, require_area_polygon, point_fallback_buffer_m, fallback_to_level, contract_ref, code_entrypoint` | `build_division_store.levels_cfg_csv` | `15` (`build_division_store`) | `config/contracts/contract_build_division_store.yaml` | `core/logic_build_division_store.py` |
| **`05`** | `road_magnets_cfg.csv` | **`12`** | `14` | `road_class` | `road_class, enabled, is_habitable_magnet, class_prio, default_speed_kmh, densify_step_m, is_calm_class, stress_weight_base, stress_weight_30kmh, highway_target_slug, routing_stratum, highway_entry_rule_enum, contract_ref, code_entrypoint` | `build_road_magnets_res12.road_magnets_cfg_csv` | `18` (`build_road_magnets_res12`), `21` (`build_daas_index_res12`) | `road_magnets_res12`, `highway_access_targets`, `NONE` | `core/logic_build_road_magnets_res12.py` |
| **`06`** | `facade_snapping_cfg.csv` | **`6`** | `14` | `entity_role` | `entity_role, source_schema, enabled, snap_max_dist_m, active_facade_max_dist_m, to_building_max_dist_m, bbox_pad_m, boundary_simplify_tol_m, min_bosa_units_lock_res, min_bosa_addrs_lock_res, snapping_rule_enum, export_rows_mode, contract_ref, code_entrypoint` | `snap_facade_entities_res12.facade_snapping_cfg_csv` | `19` (`snap_facade_entities_res12`) | `super_magnet_features`, `magnet_bosa_stats_res12` (`contract_snap_facade_entities_res12.yaml`) | `core/logic_snap_facade_entities_res12.py` |
| **`07`** | `local_nuisances_cfg.csv` | **`10`** | `12` | `dist_col_name` | `dist_col_name, enabled, source_stage, source_table_or_schema, filter_sql_rule_enum, filter_values_pipe, geom_measurement_rule_enum, h3_res8_halo_ring_k, fallback_max_dist_m, nuisance_or_amenity_kind, contract_ref, code_entrypoint` | `compute_local_nuisances_res12.local_nuisances_cfg_csv` | `20` (`compute_local_nuisances_res12`) | `magnet_nuisances_res12` (`contract_compute_local_nuisances_res12.yaml`) | `core/logic_compute_local_nuisances_res12.py` |
| **`08`** | `daas_variables_cfg.csv` | **`29`** | `11` | `var_name` | `var_name, var_family, enabled, aggregation_scope, formula_rule_enum, param_1, param_2, fallback_default, confidence_weight, contract_ref, code_entrypoint` | `build_daas_index_res12.daas_variables_cfg_csv` | `21` (`build_daas_index_res12`) | `super_magnet_index` (`contract_build_daas_index_res12.yaml`) | `core/logic_build_daas_index_res12.py` |
| **`09`** | `brands_affluence_cfg.csv` | **`158`** | `10` | `brand_pattern` | `brand_pattern, affluence_tier, affluence_score, gravity_weight, fallback_basic_category, fallback_category, requires_brand_or_exact, enabled, contract_ref, code_entrypoint` | `build_daas_index_res12.brands_affluence_cfg_csv`, `build_pyramid_poles_nms.brands_affluence_cfg_csv` | `12` (`filter_entity_store`), `21` (`build_daas_index_res12`), `25` (`build_pyramid_poles_nms`) | `super_magnet_index` (`contract_build_daas_index_res12.yaml`) | `core/logic_build_daas_index_res12.py` |
| **`10`** | `pyramid_strata_nms_cfg.csv` | **`6`** | `23` | `pole_stratum_slug` | `pole_stratum_slug, routing_stratum, level_id, h3_res, ring_k, nms_k, ring_weights_pipe, tau_low, tau_med_urban, tau_high, tau_abs_floor, rel_res8_ratio, rural_max_origins_res8, input_quota_groups_pipe, walk_s_m, bike_s_m, tc_s_m, auto_s_m, knn_quota, knn_safety_margin, enabled, contract_ref, code_entrypoint` | `build_pyramid_poles_nms.pyramid_strata_nms_cfg_csv` | `25` (`build_pyramid_poles_nms`) | `elected_nms_poles_res11` (`contract_build_pyramid_poles_nms.yaml`) | `core/logic_build_pyramid_poles_nms.py` |
| **`11`** | `routing_tuples_cfg.csv` | **`795`** | `22` | `tuple_slug` | `tuple_slug, entity_role, primary_cat, secondary_cat, routing_stratum, quota_group_slug, geom_family, entry_strategy, s1_facade_tiers, sn_perim_tiers, area_overflow_m2, overflow_target_res, walk_s_m, bike_s_m, tc_s_m, auto_s_m, knn_quota, knn_safety_margin, is_macro_regional_target, enabled, contract_ref, code_entrypoint` | `<stage>.routing_tuples_cfg_csv` (`25`, `31..37`) | `25`, `31`, `32`, `33`, `34`, `35`, `36`, `37`, `38`, `52` | `targets_0d_point_res11`, `targets_1d_line_res11`, `targets_2d_*`, `elected_nms_poles_res11`, `NONE` | `core/logic_route_valhalla_sparse_res11.py` |
| **`12`** | `wide_daas_kpis_cfg.csv` | **`75`** | `14` | `kpi_col_name` | `kpi_col_name, output_dtype, enabled, calc_rule_enum, target_group_or_slug, routing_stratum, routing_mode, nuisance_or_perim_col, param_1, param_2, floor_or_cap_val, max_tt_filter_s, contract_ref, code_entrypoint` | `compute_tt_matrix_res12.wide_daas_kpis_cfg_csv` | `38` (`compute_tt_matrix_res12`) | `res12_tt_matrix` (`contract_compute_tt_matrix_res12.yaml`) | `core/logic_compute_tt_matrix_res12.py` |
| **`13`** | `wide_isochrone_tuples_cfg.csv` | **`795`** | `19` | `tuple_slug` | `tuple_slug, entity_role, primary_cat, secondary_cat, routing_stratum, quota_group_slug, enabled, emit_local_col, emit_individual_iso_cols, macro_feature_group, gravity_group, dedup_rule_enum, min_footprint_pct_override, walk_contours_min_m, bike_contours_min_m, tc_contours_min_m, auto_contours_min_m, contract_ref, code_entrypoint` | `build_wide_feature_table_res12.wide_isochrone_tuples_cfg_csv` | `52` (`build_wide_feature_table_res12`) | `wide_feature_bool_res12`, `wide_feature_count_res12` (`contract_build_wide_feature_table_res12.yaml`) | `core/logic_build_wide_feature_table_res12.py` |
| **`14`** | `gtfs_sources_cfg.csv` | **`4`** | `10` | `operator_name` | `operator_name, folder_name, id_prefix, enabled, default_stop_label, default_route_label, rail_fallback_mode, rail_fallback_exclude_subclasses_pipe, contract_ref, code_entrypoint` | `global.gtfs_sources_cfg_csv`, `ingest_overture_transit.gtfs_sources_cfg_csv` | `INFRA 00` (`infra_prep_gtfs`), `INFRA 10` (`infra_build_transit_baseline`), `ISO 00` (`ingest_overture_transit`) | `config/contracts/contract_infra_build_transit_baseline.yaml`, `07_transit_stop.yaml`, `08_transit_route.yaml` | `tools/build_transit_baseline.py` |
| **`15`** | `gtfs_route_types_cfg.csv` | **`12`** | `8` | `gtfs_route_type_code` | `gtfs_route_type_code, mode, category, stop_label, route_label, enabled, contract_ref, code_entrypoint` | `global.gtfs_route_types_cfg_csv` | `INFRA 10` (`infra_build_transit_baseline`) | `config/contracts/contract_infra_build_transit_baseline.yaml` | `tools/build_transit_baseline.py` |
| **`16`** | `valhalla_routing_profiles_cfg.csv` | **`4`** | `15` | `mode` | `mode, valhalla_costing, enabled, is_matrix_routable, is_isochrone_enabled, origin_res, target_res, isochrone_contours_min_pipe, denoise, generalize, costing_opt_key, costing_opt_value, date_time_type, contract_ref, code_entrypoint` | `global.valhalla_routing_profiles_cfg_csv` | `INFRA 40` (`infra_build_isochrones_res9`), `ISO 35`, `36`, `37`, `38`, `52` | `valhalla_isochrones_res9` (`contract_valhalla_isochrones_res9.yaml`) | `tools/build_valhalla_isochrones.py` |

---

## 2. Graphe de Dépendance & Jointures Inter-CSV dans le DAG (`Étapes 00 à 52`)

```
[00] ingest_overture_transit_cfg.csv (10 schemas: 8 thematic + 2 divisions)
  │
  ├──(schema_key = divisions_*)──► [15] division_levels_cfg.csv (11 regional rules L1..L5 -> division_h3_res9_bridge)
  │                                       │
  └──(schema_key = 8 themes)─────► [10, 11] build_entity_store_cfg.csv (8 schemas: H3 indexing & Res 9 physical clip)
                                          │
                                          ▼
                                   [12] filter_entity_store_cfg.csv (8 schemas: bi-level filter & Res 15 dedup)
                                          │  ◄─── JOIN brands_affluence_cfg.csv (158 patterns: rescue_null_dim1_via_brands)
                                          │
       ┌──────────────────────────────────┼──────────────────────────────────────────────┐
       ▼                                  ▼                                              ▼
[18] road_magnets_cfg.csv          [19] facade_snapping_cfg.csv                   [20] local_nuisances_cfg.csv
(12 road_class -> 1:1 magnets      (6 entity_role -> super_magnet_features        (10 dist_col_name -> h3_res8 halo
 + highway_target_slug & stratum)   emitting tuple_slug = role_dim1__dim2)         distances in magnet_nuisances_res12)
       │                                  │                                              │
       └──────────────────────────────────┼──────────────────────────────────────────────┘
                                          ▼
                                   [21] daas_variables_cfg.csv (29 vars) + brands_affluence_cfg.csv (158 patterns)
                                          │  (JOIN Stage 20 dist_*_m & road_magnets_cfg stress_weight -> 63-col super_magnet_index)
                                          ▼
                                   [25] pyramid_strata_nms_cfg.csv (6 strata)
                                          │  ◄─── JOIN routing_tuples_cfg.csv (795 tuples: quota_group_slug in input_quota_groups_pipe)
                                          │  ◄─── JOIN brands_affluence_cfg.csv (w_aff = score/50, w_loco = gravity_weight)
                                          ▼
                                   [31..37] routing_tuples_cfg.csv (795 tuples -> 27 active quota_group_slug)
                                          │  (31: 0D + 6 NMS_POLE | 32: 1D highway_target_slug | 33..34: 2D tiers R1/R2/R3
                                          │   35: Sparse Res 11 K-NN | 36: Macro Res 9 is_macro_regional_target | 37: Backprop Res 12)
                                          ├──────────────────────────────────────────────┐
                                          ▼                                              ▼
                                   [38] wide_daas_kpis_cfg.csv (75 KPIs)          [52] wide_isochrone_tuples_cfg.csv (795 tuples)
                                   (JOIN routing_tuples_cfg on target_group       (Strict 1:1 bijection with routing_tuples_cfg
                                    & local_nuisances_cfg on nuisance_col)         on tuple_slug & routing_stratum + 9 macro_cat_*)
```

### Détail des 5 Chaînes de Jointures Relationnelles Inter-CSV
1. **Chaîne Amont Sémantique (`00 -> 10 -> 11 -> 12`)** :
   - `ingest_overture_transit_cfg.csv` (`10` lignes) partage ses `8` clés thématiques `schema_key` (`addresses_address` .. `transit_route`) en relation `1:1` avec `build_entity_store_cfg.csv` (`8` lignes) et `filter_entity_store_cfg.csv` (`8` lignes), tandis que les `2` schémas `divisions_*` alimentent `division_levels_cfg.csv` (`11` règles régionalisées `ALL`, `BE-BRU`, `BE-WAL`, `BE-VLG`).
   - En étape `12`, lorsque `rescue_null_dim1_via_brands = true` (sur `places_place`), `SemanticFilteringProcessor` joint dynamiquement `brands_affluence_cfg.csv` pour injecter `(fallback_basic_category, fallback_category)` sur les POIs nommés sans catégorie primaire.
2. **Chaîne Topologique & DaaS (`18 + 19 + 20 -> 21`)** :
   - `road_magnets_cfg.csv` (`12` classes routières) fournit à la fois les poids de stress (`stress_weight_base`, `stress_weight_30kmh`, `is_calm_class`, `default_speed_kmh`) consommés en étape `21` pour `calm_street_ratio` et `traffic_stress_index`, et les `4` slugs d'accès routier `1D` (`highway_target_slug` $\in$ `{highway_motorway_axis, highway_motorway_onramp, highway_primary_road, highway_secondary_road}`) synchronisés avec `routing_tuples_cfg.csv`.
   - `local_nuisances_cfg.csv` (`10` colonnes `dist_*_m`) est en correspondance exacte `1:1` avec les `10` variables de la famille `NUISANCE_PERIM` (`formula_rule_enum = STAGE20_JOIN_OR_FALLBACK`) dans `daas_variables_cfg.csv`.
3. **Chaîne Pyramidale NMS (`19 + 21 -> 25`)** :
   - En étape `25` (`01_local_masses_and_ring3_scores.sql`), `super_magnet_features.parquet` est joint sur `routing_tuples_cfg.csv` (`f.tuple_slug = TRIM(cfg.tuple_slug)`) pour filtrer `routing_stratum != 'STRATUM_0_NON_ROUTED'` et récupérer `quota_group_slug`, puis joint sur `brands_affluence_cfg.csv` pour calculer `w_aff` et `w_loco`, et enfin agrégé selon `input_quota_groups_pipe` de `pyramid_strata_nms_cfg.csv`.
   - Les **`6` `pole_stratum_slug`** de `pyramid_strata_nms_cfg.csv` correspondent exactement aux **`6` lignes `entity_role = 'NMS_POLE'`** dans `routing_tuples_cfg.csv` et `wide_isochrone_tuples_cfg.csv`.
4. **Chaîne Matrice de Temps de Parcours (`20 + 25 + 31..37 -> 38`)** :
   - Dans `wide_daas_kpis_cfg.csv` (`75` colonnes), chaque KPI routé (`66` colonnes hors `SPINE_IDENTITY` et `STAGE20_NUISANCE_DIST`) référence via `target_group_or_slug` un `quota_group_slug` de `routing_tuples_cfg.csv` (ou `food_walk`, `ALL_LOCAL`, `central_hub`), et via `nuisance_or_perim_col` une colonne de `local_nuisances_cfg.csv` (`dist_motorway_track_m`, `dist_primary_track_m`, `dist_rail_track_m`, `dist_tram_track_m`, `dist_park_perim_m`, `dist_campus_perim_m`).
5. **Bijection des Tables Larges (`31..37 -> 52`)** :
   - `wide_isochrone_tuples_cfg.csv` (`795` lignes) est joint en bijection `1:1` sur `routing_tuples_cfg.csv` (`795` lignes) via `(tuple_slug, routing_stratum)` dans `01_selected_tuples_and_spine.sql` et `WideRes12TuplesMixin.get_wide_isochrone_tuples_cfg()`.

---

## 3. Matrice de Projection des 16 CSV dans l'Hypercube `4 Axes × 6 Modalités`

| Fichier CSV (`config/csv/`) | $A_1$ (`level_id`) | $A_2$ (`routing_stratum`) | $A_3$ (`quota_group` / `macro_grp`) | $A_4$ (`calc_rule_enum`) | $M_1$ (`Mode`) | $M_2$ (`Rang K-NN`) | $M_3$ (`Local` vs `Iso`) | $M_4$ (`raw/aff/loco`) | $M_5$ (`Urbain/Rural`) | $M_6$ (`Type/Monotonie`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `01. ingest_overture_transit_cfg.csv` | `L0` | - | `theme/type` | `hygiene_rule` | `transit` / `road` | - | `BBOX TOI` | - | - | `GEOMETRY` |
| `02. build_entity_store_cfg.csv` | `Res 8..10` | - | `schema_key` | `h3_index_strategy` | - | - | `Stage 10/11` | - | - | `MULTI*` |
| `03. filter_entity_store_cfg.csv` | `Res 15` | - | `dim1 / dim2` | `min_confidence` | - | - | `dedup_res=15` | `brand rescue` | - | `1:1_DEDUP_PT` |
| `04. division_levels_cfg.csv` | `L1..L5` (`Res 9`) | - | `level_slug` | `require_area_poly` | - | - | `buffer_m` | - | `BRU/WAL/VLG` | `1:1_CONTOUR` |
| `05. road_magnets_cfg.csv` | `Res 12 / 11` | **`X`** (`S0_POLE` / `S0_NON`) | `highway_target_slug` | `highway_entry_rule` | `speed_kmh` | - | `densify 2.5m` | `stress_weight` | - | `1:1_RES12` |
| `06. facade_snapping_cfg.csv` | `Res 12` (`Halo R8`) | - | `entity_role` | `snapping_rule_enum` | `corridor 14m` | `1:1` / `1:M` | `snap_max_dist` | `BOSA lock` | - | `export_rows_mode` |
| `07. local_nuisances_cfg.csv` | `Res 12` (`Halo R8`) | - | `nuisance_kind` | `geom_measurement` | - | `k=3` (`R8`) | `fallback_max` | - | - | `DOUBLE (m)` |
| `08. daas_variables_cfg.csv` | `Res 12 / 10 / 9` | - | `var_family` | `formula_rule_enum` | - | `Ring-1 / Ring-3` | `aggregation_scope` | `conf_weight` | - | `DOUBLE [0..100]` |
| `09. brands_affluence_cfg.csv` | `Res 12 / 10 / 9` | - | `fallback_cat` | `word-boundary rx` | - | - | - | **`X`** (`score`, `gw`) | - | `affluence_tier` |
| `10. pyramid_strata_nms_cfg.csv` | **`X`** (`L1..L3`) | **`X`** (`S1..S3`) | **`X`** (`pole_stratum`) | `Ring-3 + NMS k=3` | **`X`** (`s:m`) | **`X`** (`q + m`) | `ring_k = 3` | **`X`** (`1.0|0.7|0.4|0.2`) | **`X`** (`tau`, `rural_max`) | `elected_poles` |
| `11. routing_tuples_cfg.csv` | **`X`** (`Res 12..9`) | **`X`** (`5` strates) | **`X`** (`27` `quota_group`) | `entry_strategy` | **`X`** (`s:m`) | **`X`** (`q + m`) | `tiers R1/R2/R3` | - | `is_macro` | `0D / 1D / 2D` |
| `12. wide_daas_kpis_cfg.csv` | **`X`** (`L0..L3`) | **`X`** (`5` strates) | **`X`** (`target_group`) | **`X`** (`11` familles) | **`X`** (`mode`) | **`X`** (`k=1,2,3`) | `max_tt_filter` | `Hansen / Scale` | - | **`X`** (`SMALLINT/DOUBLE`) |
| `13. wide_isochrone_tuples_cfg.csv` | **`X`** (`L0..L3`) | **`X`** (`5` strates + `MACRO`) | **`X`** (`9` `macro_cat_*`) | `dedup_rule_enum` | **`X`** (`4` modes) | - | **`X`** (`local` vs `c:d`) | `entity_weight` | `min_footprint` | **`X`** (`BOOLEAN/INTEGER`) |
| `14. gtfs_sources_cfg.csv` | `L0` | - | `operator_name` | `rail_fallback_mode` | `transit` | - | `id_prefix` | - | - | `1:1_OP` |
| `15. gtfs_route_types_cfg.csv` | `L0` | - | `category` | `route_type_code` | `tram/metro/rail/bus` | - | `stop/route_label` | - | - | `1:1_CODE` |
| `16. valhalla_routing_profiles_cfg.csv` | `Res 8 / 9` | - | `valhalla_costing` | `is_matrix_routable` | **`X`** (`4` modes) | - | `contours_pipe` | `costing_opt` | `date_time_type` | `isochrones_res9` |

---

## 4. Surcharges Non-Destructives Time Capsule & Garde-Fous *Fail-Fast* (`[GLOBAL-ARC-4]`, `[GLOBAL-ARC-25]`, `[GLOBAL-ARC-30]`, `[REG-VAL-08]`)

### 4.1. Consolidation & Surcharges Non-Destructives (`core/utils/time_capsule/capsule_csv_consolidator.py`)
Lors de l'appel à `freeze_run_artifacts(run_dir, config, version)` au démarrage du pipeline :
1. **`consolidate_run_csv_configs(run_dir, config)`** recense toutes les clés `<stage_id>.*_cfg_csv` actives dans `config`, lit chaque fichier source `config/csv/<name>_cfg.csv` en préservant ses lignes de commentaires `#`, et applique en mémoire les surcharges non-destructives déclarées sous la forme :
   ```ini
   ; [GLOBAL-ARC-35] Example non-destructive CSV row override in override/*.ini
   ingest_overture_transit.override.transit_route = {"hygiene_rule_enum": "NONE"}
   ingest_overture_transit.override.divisions_division = {"enabled": False}
   ```
2. **Validation *Fail-Fast* des clés et colonnes (`_apply_stage_csv_overrides`)** :
   - Si la clé de ligne `<row_key>` n'existe pas dans `col[0]` du CSV cible, une `KeyError` taguée `[GLOBAL-ARC-25] Unknown CSV override row key` est immédiatement levée ;
   - Si le nom de colonne `<col_name>` n'existe pas dans l'en-tête `headers` du CSV cible, une `KeyError` taguée `[GLOBAL-ARC-25] Unknown CSV override column` est immédiatement levée (vérifié par `test_GLOBAL_ARC_04_strict_enforcement.py`).
3. **Gel dans `run_dir/csv/*_cfg.csv` & Redirection des pointeurs** : le CSV consolidé est écrit dans `run_dir/csv/<name>_cfg.csv`, le pointeur `config['<stage_id>.*_cfg_csv']` est redirigé vers ce fichier figé, et la trace complète est inscrite dans `run_dir/dag_routing_audit.txt` (`CONSOLIDATED TIME CAPSULE CSV CONFIGS`), laissant le fichier SSOT `config/csv/<name>_cfg.csv` **100 % intact sur le disque**.

### 4.2. Les 5 Invariants *Fail-Fast* du Pont `routing_stratum` (`_validate_routing_stratum_csv`)
À chaque chargement d'un CSV dans DuckDB via `RelationIntrospectionMixin.load_cfg_csv_to_temp_table()` (`core/mixins/base_processor/mixin_relation_introspection.py`), la méthode `_validate_routing_stratum_csv()` vérifie sur les 5 fichiers de `_STRATUM_CSV_NAMES` :
1. **Appartenance stricte à `_VALID_ROUTING_STRATA`** : toute valeur `routing_stratum` hors `{"STRATUM_0_DISCRETE_POLE", "STRATUM_1_PROXIMITY_R11", "STRATUM_2_QUARTER_R10", "STRATUM_3_CATCHMENT_R9", "STRATUM_0_NON_ROUTED"}` lève une `ValueError` taguée `[REG-VAL-08] [GLOBAL-ARC-25]`.
2. **Invariants `routing_tuples_cfg.csv`** :
   - Tout tuple `STRATUM_0_DISCRETE_POLE` doit avoir `enabled = true`, `knn_quota >= 1` et `quota_group_slug != 'NONE'` ;
   - Tout tuple `STRATUM_0_NON_ROUTED` doit avoir `enabled = false`, `knn_quota == 0` et `quota_group_slug == 'NONE'` ;
   - Tout tuple non-`NMS_POLE` ayant `knn_quota > 0` doit appartenir à `STRATUM_0_DISCRETE_POLE` avec `enabled = true`.
3. **Invariants `pyramid_strata_nms_cfg.csv`** : chaque strate doit appartenir à `STRATUM_1..3` avec `h3_res in (9, 10, 11)`, `ring_k == 3`, `nms_k == 3`, `0 < tau_abs_floor <= tau_med_urban` et `knn_quota >= 1`.
4. **Invariants `wide_daas_kpis_cfg.csv`** : `target_group_or_slug == 'NONE'` $\iff$ `routing_stratum == 'STRATUM_0_NON_ROUTED'`.
5. **Invariants `road_magnets_cfg.csv`** : `highway_target_slug == 'NONE'` $\iff$ `routing_stratum == 'STRATUM_0_NON_ROUTED'` (et `STRATUM_0_DISCRETE_POLE` sinon).

### 4.3. Validation Croisée `1:1` (`mixin_wide_res12_tuples.py`) & Graphe de Traçabilité (`mixin_exception_sig_auditor.py`)
- **En exécution (`Stage 52`)** : `WideRes12TuplesMixin.get_wide_isochrone_tuples_cfg()` vérifie que chaque `tuple_slug` de `wide_isochrone_tuples_cfg.csv` existe dans `routing_tuples_cfg.csv` avec le même `routing_stratum`, et que tout tuple activant `emit_individual_iso_cols = true` possède `enabled = true` et `knn_quota >= 1` dans `routing_tuples_cfg.csv`.
- **En audit statique pré-vol (`make check-q` $\to$ `1. WORKSPACE`)** : `ExceptionAndSignatureAuditorMixin.collect_traceability_graph_issues()` (`tools/mixins/audit_workspace/mixin_exception_sig_auditor.py`) inspecte chacune des lignes des 16 fichiers `config/csv/*.csv` et vérifie en mode **Multi-DAG (`[GLOBAL-ARC-52]`)** que :
  1. Le fichier Python pointé par `code_entrypoint` existe physiquement dans `/app` ;
  2. Le contrat YAML ou `contract_id` pointé par `contract_ref` existe dans `config/contracts/` ;
  3. L'étape `source_stage` (dans `local_nuisances_cfg.csv`) appartient à l'union globale des étapes enregistrées `get_all_dag_stage_ids(cfg)` (`25` étapes : `20` `ISO` + `5` `INFRA`), tandis que la validation topologique `depends_on` (`test_GLOBAL_ARC_30_pipeline_ini_sync.py`) reste strictement scopée par DAG afin d'empêcher toute dépendance inter-DAG implicite.
