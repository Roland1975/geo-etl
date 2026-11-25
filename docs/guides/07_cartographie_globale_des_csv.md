# docs/guides/07_cartographie_globale_des_csv.md

# Cartographie Globale des 25 CSV SSOT : Schémas, Portée Multi-Pays `country_iso2`, Périmètres Transfrontaliers & Garde-Fous Multi-DAG (`v1.62`)

Ce guide dresse l'inventaire exhaustif des **25 tables de configuration paramétrique `config/csv/*_cfg.csv`** qui pilotent le pipeline Multi-DAG `GEO-ETL v1.62` (`28` étapes au total : `20` étapes `ISO` + `5` étapes `INFRA` + `3` étapes `OVERTURE`, réparties en `18` tables métier `ISO` + `7` référentiels transverses périmètres/OSM/GTFS/Valhalla, dont **`12` tables à colonne `country_iso2`** + `perimeters_toi_cfg.csv` filtrées dynamiquement par `global.active_countries`). Il documente leurs schémas exacts, leurs clés `.ini`, le graphe de leurs jointures SQL/FK, leur projection dans l'Hypercube `4 Axes × 6 Modalités` et les mécanismes de surcharge non-destructive Time Capsule.

---

## 1. Tableau Maître des 25 Fichiers `config/csv/*_cfg.csv`

Chaque fichier CSV porte un en-tête à 1 ligne (`# config/csv/<nom>.csv`), un dictionnaire documentaire en anglais (`# [BUSINESS RULES & ENUMS DICTIONARY]`), une ligne d'en-tête CSV dont la première colonne (`col[0]`) constitue la clé primaire immuable (unicité vérifiée en Fail-Fast), et des colonnes de traçabilité (`contract_ref`, `code_entrypoint`) auditées statiquement par `tools/audit_workspace.py`.

| # | Fichier CSV (`config/csv/`) | `rows` (Données) | `cols` | Clé Primaire (`col[0]`) | Liste Complète des Colonnes (`col[0] .. col[N-1]`) | Clé(s) `.ini` Associée(s) | Étape(s) DAG Consommatrice(s) | Contrat YAML Cible (`contract_ref`) | Module Python (`code_entrypoint`) |
| :---: | :--- | :---: | :---: | :--- | :--- | :--- | :--- | :--- | :--- |
| **`01`** | `ingest_overture_transit_cfg.csv` | **`10`** | `13` | `schema_key` | `schema_key, theme, type, source_kind, enabled, cardinality, geom_norm_rule, bbox_clip_rule, hygiene_rule_enum, filter_in_dim1, filter_in_dim2, contract_ref, code_entrypoint` | `ingest_overture_transit.schemas_cfg_csv` | `00` (`ingest_overture_transit`) | `config/contracts/ingest_overture_transit/01..10_*.yaml` | `core/logic_ingest_overture_transit.py` |
| **`02`** | `build_entity_store_cfg.csv` | **`8`** | `11` | `schema_key` | `schema_key, theme, type, enabled, expected_multi_geom, h3_index_strategy, simplify_tol_m, min_polygon_area_m2, segmentize_step_m, contract_ref, code_entrypoint` | `build_entity_store.entity_cfg_csv`, `build_entity_clipped_store.entity_cfg_csv` | `10` (`build_entity_store`), `11` (`build_entity_clipped_store`) | `config/contracts/contract_build_entity_store.yaml` (+ `clipped_store`) | `core/logic_build_entity_store.py` |
| **`03`** | `filter_entity_store_cfg.csv` | **`8`** | `16` | `schema_key` | `schema_key, theme, type, enabled, filter_in_dim1, preserve_dim2, allow_null_dim1, min_confidence, low_min_confidence, low_conf_categories_pipe, rescue_null_dim1_via_brands, dedup_points_h3_res, exclude_dim2_pipe, allowed_dim1_pipe, contract_ref, code_entrypoint` | `filter_entity_store.filter_cfg_csv` | `12` (`filter_entity_store`), `18`, `21` | `config/contracts/contract_build_entity_store.yaml` | `core/logic_filter_entity_store.py` |
| **`04`** | `division_levels_cfg.csv` | **`27`** | `14` | `rule_id` | `rule_id, country_iso2, region_scope, hierarchy_level, level_slug, output_filename, overture_subtypes_pipe, parent_subtypes_pipe, require_area_polygon, point_fallback_buffer_m, fallback_to_level, is_extra_provincial_fallback, contract_ref, code_entrypoint` | `build_division_store.levels_cfg_csv` | `15` (`build_division_store`) | `config/contracts/contract_build_division_store.yaml` | `core/logic_build_division_store.py` |
| **`05`** | `road_magnets_cfg.csv` | **`12`** | `14` | `road_class` | `road_class, enabled, is_habitable_magnet, class_prio, default_speed_kmh, densify_step_m, is_calm_class, stress_weight_base, stress_weight_30kmh, highway_target_slug, routing_stratum, highway_entry_rule_enum, contract_ref, code_entrypoint` | `build_road_magnets_res12.road_magnets_cfg_csv`, `prep_origins_res11.road_magnets_cfg_csv` | `18` (`build_road_magnets_res12`), `21` (`build_daas_index_res12`), `30`, `36` | `road_magnets_res12`, `highway_access_targets`, `NONE` | `core/logic_build_road_magnets_res12.py` |
| **`06`** | `street_lexical_rules_cfg.csv` | **`105`** | `8` | `rule_id` | `rule_id, country_iso2, rule_kind, token_or_regex, priority, enabled, contract_ref, code_entrypoint` | `build_road_magnets_res12.street_lexical_rules_cfg_csv`, `snap_facade_entities_res12.street_lexical_rules_cfg_csv` | `18` (`build_road_magnets_res12`), `19` (`snap_facade_entities_res12`) | `road_topology_res12` | `core/logic_build_road_magnets_res12.py` |
| **`07`** | `facade_snapping_cfg.csv` | **`6`** | `19` | `entity_role` | `entity_role, country_iso2, source_schema, enabled, snap_max_dist_m, active_facade_max_dist_m, to_building_max_dist_m, bbox_pad_m, boundary_simplify_tol_m, min_bosa_units_lock_res, min_bosa_addrs_lock_res, snapping_rule_enum, export_rows_mode, exclude_subtypes_pipe, unnamed_green_subtypes_pipe, default_operator_fallback, address_tuple_slug, contract_ref, code_entrypoint` | `snap_facade_entities_res12.facade_snapping_cfg_csv` | `19` (`snap_facade_entities_res12`) | `super_magnet_features`, `magnet_bosa_stats_res12` (`contract_snap_facade_entities_res12.yaml`) | `core/logic_snap_facade_entities_res12.py` |
| **`08`** | `poi_to_building_cat_cfg.csv` | **`55`** | `9` | `rule_id` | `rule_id, country_iso2, poi_primary_cat_pattern, match_mode, building_primary_cat, priority, enabled, contract_ref, code_entrypoint` | `snap_facade_entities_res12.poi_to_building_cat_cfg_csv` | `19` (`snap_facade_entities_res12`) | `building_3d_bosa_res12` | `core/logic_snap_facade_entities_res12.py` |
| **`09`** | `building_3d_rules_cfg.csv` | **`33`** | `10` | `rule_id` | `rule_id, country_iso2, rule_family, rule_key, regex_or_cats_pipe, num_val_1, num_val_2, enabled, contract_ref, code_entrypoint` | `snap_facade_entities_res12.building_3d_rules_cfg_csv`, `build_daas_index_res12.building_3d_rules_cfg_csv` | `19` (`snap_facade_entities_res12`), `21` (`build_daas_index_res12`) | `building_3d_bosa_res12`, `super_magnet_index` | `core/logic_snap_facade_entities_res12.py` |
| **`10`** | `local_nuisances_cfg.csv` | **`10`** | `13` | `dist_col_name` | `dist_col_name, enabled, source_stage, source_table_or_schema, filter_sql_rule_enum, filter_values_pipe, geom_measurement_rule_enum, h3_res8_halo_ring_k, fallback_max_dist_m, nuisance_or_amenity_kind, extra_poly_classes_pipe, contract_ref, code_entrypoint` | `compute_local_nuisances_res12.local_nuisances_cfg_csv` | `20` (`compute_local_nuisances_res12`), `38` | `magnet_nuisances_res12` (`contract_compute_local_nuisances_res12.yaml`) | `core/logic_compute_local_nuisances_res12.py` |
| **`11`** | `daas_variables_cfg.csv` | **`29`** | `11` | `var_name` | `var_name, var_family, enabled, aggregation_scope, formula_rule_enum, param_1, param_2, fallback_default, confidence_weight, contract_ref, code_entrypoint` | `build_daas_index_res12.daas_variables_cfg_csv`, `build_road_magnets_res12.daas_variables_cfg_csv` | `18`, `21` (`build_daas_index_res12`) | `super_magnet_index` (`contract_build_daas_index_res12.yaml`) | `core/logic_build_daas_index_res12.py` |
| **`12`** | `brands_affluence_cfg.csv` | **`194`** | `11` | `brand_pattern` | `brand_pattern, country_iso2, affluence_tier, affluence_score, gravity_weight, fallback_basic_category, fallback_category, requires_brand_or_exact, enabled, contract_ref, code_entrypoint` | `build_daas_index_res12.brands_affluence_cfg_csv`, `build_pyramid_poles_nms.brands_affluence_cfg_csv` | `12` (`filter_entity_store`), `21` (`build_daas_index_res12`), `25` (`build_pyramid_poles_nms`) | `super_magnet_index` (`contract_build_daas_index_res12.yaml`) | `core/logic_build_daas_index_res12.py` |
| **`13`** | `pyramid_strata_nms_cfg.csv` | **`6`** | `24` | `pole_stratum_slug` | `pole_stratum_slug, routing_stratum, level_id, h3_res, ring_k, nms_k, ring_weights_pipe, tau_low, tau_med_urban, tau_high, tau_abs_floor, rel_res8_ratio, rel_res8_mean_floor, rural_max_origins_res8, input_quota_groups_pipe, walk_s_m, bike_s_m, tc_s_m, auto_s_m, knn_quota, knn_safety_margin, enabled, contract_ref, code_entrypoint` | `build_pyramid_poles_nms.pyramid_strata_nms_cfg_csv` | `25` (`build_pyramid_poles_nms`) | `elected_nms_poles_res11` (`contract_build_pyramid_poles_nms.yaml`) | `core/logic_build_pyramid_poles_nms.py` |
| **`14`** | `routing_tuples_cfg.csv` | **`799`** | `24` | `tuple_slug` | `tuple_slug, entity_role, primary_cat, secondary_cat, routing_stratum, quota_group_slug, geom_family, entry_strategy, s1_facade_tiers, sn_perim_tiers, area_overflow_m2, overflow_target_res, walk_s_m, bike_s_m, tc_s_m, auto_s_m, knn_quota, knn_safety_margin, is_macro_regional_target, enabled, canonical_cat_key, is_2d_terminal_node, contract_ref, code_entrypoint` | `<stage>.routing_tuples_cfg_csv` (`25`, `31..37`) | `25`, `31`, `32`, `33`, `34`, `35`, `36`, `37`, `38`, `52` | `targets_0d_point_res11`, `targets_1d_line_res11`, `targets_2d_*`, `elected_nms_poles_res11`, `NONE` | `core/logic_route_valhalla_sparse_res11.py` |
| **`15`** | `targets_0d_hygiene_cfg.csv` | **`22`** | `13` | `rule_id` | `rule_id, country_iso2, tuple_slug, corrob_roles_pipe, corrob_sec_cats_pipe, exclude_name_regex, include_name_regex, allow_explicit_brand, guard_in_tt_matrix, guard_in_wide_res12, enabled, contract_ref, code_entrypoint` | `prep_targets_0d_point.targets_0d_hygiene_cfg_csv`, `compute_tt_matrix_res12.targets_0d_hygiene_cfg_csv`, `build_wide_feature_table_res12.targets_0d_hygiene_cfg_csv` | `31` (`prep_targets_0d_point`), `38` (`compute_tt_matrix_res12`), `52` (`build_wide_feature_table_res12`) | `targets_0d_point_res11` | `core/logic_prep_targets_0d_point.py` |
| **`16`** | `wide_daas_kpis_cfg.csv` | **`75`** | `16` | `kpi_col_name` | `kpi_col_name, output_dtype, enabled, calc_rule_enum, target_group_or_slug, routing_stratum, routing_mode, nuisance_or_perim_col, param_1, param_2, floor_or_cap_val, max_tt_filter_s, fallback_num_s, fallback_den_s, contract_ref, code_entrypoint` | `compute_tt_matrix_res12.wide_daas_kpis_cfg_csv` | `38` (`compute_tt_matrix_res12`) | `res12_tt_matrix` (`contract_compute_tt_matrix_res12.yaml`) | `core/logic_compute_tt_matrix_res12.py` |
| **`17`** | `wide_isochrone_tuples_cfg.csv` | **`799`** | `19` | `tuple_slug` | `tuple_slug, entity_role, primary_cat, secondary_cat, routing_stratum, quota_group_slug, enabled, emit_local_col, emit_individual_iso_cols, macro_feature_group, gravity_group, dedup_rule_enum, min_footprint_pct_override, walk_contours_min_m, bike_contours_min_m, tc_contours_min_m, auto_contours_min_m, contract_ref, code_entrypoint` | `build_wide_feature_table_res12.wide_isochrone_tuples_cfg_csv` | `38`, `52` (`build_wide_feature_table_res12`) | `wide_feature_bool_res12`, `wide_feature_count_res12` (`contract_build_wide_feature_table_res12.yaml`) | `core/logic_build_wide_feature_table_res12.py` |
| **`18`** | `macro_feature_groups_cfg.csv` | **`9`** | `9` | `macro_feature_group` | `macro_feature_group, country_iso2, walk_contours_min_m, bike_contours_min_m, tc_contours_min_m, auto_contours_min_m, enabled, contract_ref, code_entrypoint` | `build_wide_feature_table_res12.macro_feature_groups_cfg_csv` | `52` (`build_wide_feature_table_res12`) | `wide_feature_bool_res12` | `core/logic_build_wide_feature_table_res12.py` |
| **`19`** | `gtfs_sources_cfg.csv` | **`10`** | **`16`** | `operator_name` | `operator_name, country_iso2, folder_name, id_prefix, enabled, default_stop_label, default_route_label, rail_fallback_mode, rail_fallback_exclude_subclasses_pipe, operator_release_tag, fallback_release_tag, valid_from, valid_to, prune_polygon_scope, contract_ref, code_entrypoint` | `global.gtfs_sources_cfg_csv`, `ingest_overture_transit.gtfs_sources_cfg_csv` | `INFRA 00` (`infra_prep_gtfs`), `INFRA 10` (`infra_build_transit_baseline`), `ISO 00` (`ingest_overture_transit`) | `config/contracts/contract_infra_build_transit_baseline.yaml`, `07_transit_stop.yaml`, `08_transit_route.yaml` | `tools/build_transit_baseline.py` |
| **`20`** | `gtfs_route_types_cfg.csv` | **`12`** | `8` | `gtfs_route_type_code` | `gtfs_route_type_code, mode, category, stop_label, route_label, enabled, contract_ref, code_entrypoint` | `global.gtfs_route_types_cfg_csv`, `snap_facade_entities_res12.gtfs_route_types_cfg_csv`, `probe_regional_macro_routes.gtfs_route_types_cfg_csv`, `backprop_tt_edges_res12.gtfs_route_types_cfg_csv` | `INFRA 10`, `ISO 19`, `36`, `37` | `config/contracts/contract_infra_build_transit_baseline.yaml` | `tools/build_transit_baseline.py` |
| **`21`** | `valhalla_routing_profiles_cfg.csv` | **`4`** | `15` | `mode` | `mode, valhalla_costing, enabled, is_matrix_routable, is_isochrone_enabled, origin_res, target_res, isochrone_contours_min_pipe, denoise, generalize, costing_opt_key, costing_opt_value, date_time_type, contract_ref, code_entrypoint` | `global.valhalla_routing_profiles_cfg_csv` | `INFRA 40` (`infra_build_isochrones_res9`), `ISO 35`, `36`, `37`, `38`, `52` | `valhalla_isochrones_res9` (`contract_valhalla_isochrones_res9.yaml`) | `tools/build_valhalla_isochrones.py` |
| **`22`** | `gtfs_prune_polygons_cfg.csv` | **`2`** | **`7`** | `prune_polygon_scope` | `prune_polygon_scope, country_iso2, polygon_wkt, description, enabled, contract_ref, code_entrypoint` | `global.gtfs_prune_polygons_cfg_csv` | `INFRA 00` (`infra_prep_gtfs`), `INFRA 20`, `INFRA 40` | `NONE` (emprunté dans `gtfs_bundle_hash`) | `core/utils/execution/exec_gtfs_profiles.py` |
| **`23`** | `gtfs_profiles_cfg.csv` | **`4`** | **`12`** | `profile_id` | `profile_id, country_iso2, transit_reference_date, transit_reference_time, prune_polygon_scope, gtfs_min_stops_per_trip, calendar_patch_start_date, calendar_patch_end_date, stop_times_window, enabled, contract_ref, code_entrypoint` | `global.gtfs_profiles_cfg_csv` | `INFRA 00..40`, `ISO 35`, `36`, `52`, `infra_preflight_guard` | `config/contracts/contract_valhalla_isochrones_res9.yaml` | `core/utils/execution/exec_gtfs_profiles.py` |
| **`24`** | `perimeters_toi_cfg.csv` | **`15`** | **`21`** | `toi_slug` | `toi_slug, min_lon, min_lat, max_lon, max_lat, active_countries_pipe, default_country_iso2, default_region_scope, metric_crs, halo_buffer_km, central_hub_lat, central_hub_lon, valhalla_probe_origin_lat, valhalla_probe_origin_lon, valhalla_probe_target_lat, valhalla_probe_target_lon, osm_bundle_id, default_gtfs_profile, enabled, contract_ref, code_entrypoint` | `global.perimeters_toi_cfg_csv` | `OVERTURE 00`, `INFRA 20..40`, `ISO 00..52`, `tools/toggle_aliases.py` | `NONE` (socle déclaratif TOI/halo/CRS) | `core/utils/geometry/halo_envelope.py` |
| **`25`** | `osm_sources_cfg.csv` | **`14`** | **`9`** | `osm_source_id` | `osm_source_id, osm_bundle_id, country_iso2, pbf_filename, geofabrik_region, merge_order, enabled, contract_ref, code_entrypoint` | `global.osm_sources_cfg_csv` | `INFRA 20` (`infra_build_valhalla_graph`), `exec_valhalla_cache` | `config/contracts/contract_valhalla_cache.yaml` | `core/logic_infra_build_valhalla_graph.py` |

---

## 2. Graphe de Dépendance & Jointures Inter-CSV dans le DAG (`INFRA 00..40` & `ISO 00..52`)

```text
[GLOBAL]       perimeters_toi_cfg.csv (15 périmètres : 9 BE + 6 transfrontaliers, halo_buffer_km, metric_crs)
                 ├──(FK default_gtfs_profile)──► gtfs_profiles_cfg.csv (4 profils, country_iso2 -> exec_gtfs_profiles.py)
                 └──(FK osm_bundle_id)─────────► osm_sources_cfg.csv (14 sources / 6 bundles multi-PBF, country_iso2)
[INFRA 00..40] gtfs_prune_polygons_cfg.csv (2 scopes, country_iso2)
                 ▲  ▲ (FK prune_polygon_scope)
                 │  └── gtfs_profiles_cfg.csv
                 └───── gtfs_sources_cfg.csv (10 ops BE/LU/FR/NL/DE, 16 cols, country_iso2 -> mixin_gtfs_catalog.py)
               gtfs_route_types_cfg.csv (12 codes -> INFRA 10, ISO 19, 36, 37)
               valhalla_routing_profiles_cfg.csv (4 modes -> INFRA 40, ISO 35, 36, 37, 38, 52)
  │
[00] ingest_overture_transit_cfg.csv (10 schemas: 8 thematic + 2 divisions)
  │
  ├──(schema_key = divisions_*)──► [15] division_levels_cfg.csv (27 multi-country rules L1..L5 -> division_h3_res9_bridge)
  │                                       │
  └──(schema_key = 8 themes)─────► [10, 11] build_entity_store_cfg.csv (8 schemas: H3 indexing & Res 9 physical clip)
                                          │
                                          ▼
                                   [12] filter_entity_store_cfg.csv (8 schemas: bi-level filter & Res 15 dedup)
                                          │  ◄─── JOIN brands_affluence_cfg.csv (194 patterns, country_iso2)
                                          │
       ┌──────────────────────────────────┼──────────────────────────────────────────────┐
       ▼                                  ▼                                              ▼
[18] road_magnets_cfg.csv          [19] facade_snapping_cfg.csv                   [20] local_nuisances_cfg.csv
  + street_lexical_rules_cfg.csv     + street_lexical_rules_cfg.csv (105 rules)    (10 dist_col_name + extra_poly
  (12 road_class + lexical macro)    + poi_to_building_cat_cfg.csv (55 rules)       _classes_pipe -> Stage 20)
                                     + building_3d_rules_cfg.csv (33 rules)
       │                                  │                                              │
       └──────────────────────────────────┼──────────────────────────────────────────────┘
                                          ▼
                                   [21] daas_variables_cfg.csv (29 vars) + brands_affluence_cfg.csv + building_3d_rules_cfg.csv
                                          │  (JOIN Stage 20 dist_*_m & road_magnets_cfg stress_weight -> 63-col super_magnet_index)
                                          ▼
                                   [25] pyramid_strata_nms_cfg.csv (6 strata, rel_res8_mean_floor)
                                          │  ◄─── JOIN routing_tuples_cfg.csv (799 tuples) + brands_affluence_cfg.csv
                                          ▼
                                   [31..37] routing_tuples_cfg.csv (799 tuples: canonical_cat_key, is_2d_terminal_node)
                                          │  ◄─── JOIN targets_0d_hygiene_cfg.csv (22 rules, country_iso2 -> 31, 38, 52)
                                          ├──────────────────────────────────────────────┐
                                          ▼                                              ▼
                                   [38] wide_daas_kpis_cfg.csv (75 KPIs,          [52] wide_isochrone_tuples_cfg.csv (799 tuples)
                                    fallback_num_s / fallback_den_s)                ◄─── JOIN macro_feature_groups_cfg.csv
                                                                                         (9 macro_cat_* groups, country_iso2)
```

### Détail des 5 Chaînes de Jointures Relationnelles Inter-CSV
1. **Chaîne Amont Périmètres, INFRA, GTFS Multi-Pays & Sémantique (`INFRA -> 00 -> 10 -> 11 -> 12`)** :
   - `perimeters_toi_cfg.csv` (`15` périmètres : `9` BE + `6` transfrontaliers) porte les clés étrangères strictes `default_gtfs_profile -> gtfs_profiles_cfg.csv` et `osm_bundle_id -> osm_sources_cfg.csv` (`14` sources / `6` bundles multi-PBF).
   - `gtfs_profiles_cfg.csv` (`4` profils) et `gtfs_sources_cfg.csv` (`10` opérateurs `BE`/`LU`/`FR`/`NL`/`DE`, `16` cols) partagent la clé étrangère stricte `prune_polygon_scope -> gtfs_prune_polygons_cfg.csv` (`2` polygones WKT). `gtfs_sources_cfg.csv` référence également `gtfs_route_types_cfg.csv` (`12` codes) sur `default_stop_label` / `default_route_label`.
   - `ingest_overture_transit_cfg.csv` (`10` lignes) partage ses `8` clés thématiques `schema_key` en relation `1:1` avec `build_entity_store_cfg.csv` (`8` lignes) et `filter_entity_store_cfg.csv` (`8` lignes), tandis que les `2` schémas `divisions_*` alimentent `division_levels_cfg.csv` (`27` règles multi-pays `BE`/`FR`/`NL`/`LU`/`DE`).
   - En étape `12`, lorsque `rescue_null_dim1_via_brands = true` (`places_place`), `SemanticFilteringProcessor` joint `brands_affluence_cfg.csv` (`194` motifs scopés par `country_iso2`) pour injecter `(fallback_basic_category, fallback_category)`.
2. **Chaîne Topologique, Lexicale, 3D & DaaS (`18 + 19 + 20 -> 21`)** :
   - `street_lexical_rules_cfg.csv` (`105` règles multi-pays `FR`/`NL`/`DE`/`LB`) alimente la macro `norm_street()` partagée entre les étapes `18` et `19`.
   - `facade_snapping_cfg.csv` (`6` rôles, `country_iso2`), `poi_to_building_cat_cfg.csv` (`55` règles), `building_3d_rules_cfg.csv` (`33` règles 3D partagées avec `21`) et `gtfs_route_types_cfg.csv` pilotent intégralement l'étape `19`.
   - `road_magnets_cfg.csv` (`12` classes) et `local_nuisances_cfg.csv` (`10` colonnes `dist_*_m` + `extra_poly_classes_pipe`) alimentent les étapes `18`, `20` et `21` (`daas_variables_cfg.csv`, `29` variables).
3. **Chaîne Pyramidale NMS (`19 + 21 -> 25`)** :
   - En étape `25`, `super_magnet_features.parquet` est joint sur `routing_tuples_cfg.csv`, `brands_affluence_cfg.csv` et `pyramid_strata_nms_cfg.csv` (`6` strates `NMS_POLE` en bijection avec `routing_tuples_cfg.csv`).
4. **Chaîne Routage, Hygiène 0D & Matrice de Centralité (`20 + 25 + 31..37 -> 38`)** :
   - `targets_0d_hygiene_cfg.csv` (`22` règles multi-pays `country_iso2`, FK `tuple_slug -> routing_tuples_cfg.csv`) filtre les faux positifs 0D en étape `31` et garde les replis bruts des étapes `38` et `52`.
   - `wide_daas_kpis_cfg.csv` (`75` colonnes, `16` cols incluant `fallback_num_s` et `fallback_den_s`) pilote le pivot `03_tt_matrix_pivot.sql` en correspondance `1:1` avec `contract_compute_tt_matrix_res12.yaml`.
5. **Bijection des Tables Larges & Macro-Groupes (`31..37 -> 52`)** :
   - `wide_isochrone_tuples_cfg.csv` (`799` lignes) est joint en bijection `1:1` sur `routing_tuples_cfg.csv` (`799` lignes) via `(tuple_slug, routing_stratum)` et en FK stricte sur `macro_feature_groups_cfg.csv` (`9` groupes `macro_cat_*`, `country_iso2='*'`).

---

## 3. Matrice de Projection des 25 CSV dans l'Hypercube `4 Axes × 6 Modalités`

| Fichier CSV (`config/csv/`) | $A_1$ (`level_id`) | $A_2$ (`routing_stratum`) | $A_3$ (`quota_group` / `macro_grp`) | $A_4$ (`calc_rule_enum`) | $M_1$ (`Mode`) | $M_2$ (`Rang K-NN`) | $M_3$ (`Local` vs `Iso`) | $M_4$ (`raw/aff/loco`) | $M_5$ (`Urbain/Rural` / `ISO2`) | $M_6$ (`Type/Monotonie`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `01. ingest_overture_transit_cfg.csv` | `L0` | - | `theme/type` | `hygiene_rule` | `transit` / `road` | - | `BBOX TOI` | - | - | `GEOMETRY` |
| `02. build_entity_store_cfg.csv` | `Res 8..10` | - | `schema_key` | `h3_index_strategy` | - | - | `Stage 10/11` | - | - | `MULTI*` |
| `03. filter_entity_store_cfg.csv` | `Res 15` | - | `dim1 / dim2` | `min_confidence` | - | - | `dedup_res=15` | `brand rescue` | - | `1:1_DEDUP_PT` |
| `04. division_levels_cfg.csv` | `L1..L5` (`Res 9`) | - | `level_slug` | `is_extra_prov_fb` | - | - | `buffer_m` | - | **`X`** (`country_iso2`) | `1:1_CONTOUR` |
| `05. road_magnets_cfg.csv` | `Res 12 / 11` | **`X`** (`S0_POLE` / `S0_NON`) | `highway_target_slug` | `highway_entry_rule` | `speed_kmh` | - | `densify 2.5m` | `stress_weight` | - | `1:1_RES12` |
| `06. street_lexical_rules_cfg.csv` | `Res 12` | - | `rule_kind` | `token_or_regex` | - | - | `norm_street()` | - | **`X`** (`country_iso2`) | `priority` |
| `07. facade_snapping_cfg.csv` | `Res 12` (`Halo R8`) | - | `entity_role` | `snapping_rule_enum` | `corridor 14m` | `1:1` / `1:M` | `snap_max_dist` | `BOSA lock` | **`X`** (`country_iso2`) | `export_rows_mode` |
| `08. poi_to_building_cat_cfg.csv` | `Res 12` | - | `building_primary_cat` | `match_mode` | - | - | `Stage 19` | - | **`X`** (`country_iso2`) | `priority` |
| `09. building_3d_rules_cfg.csv` | `Res 12 / 9` | - | `rule_family` | `rule_key` | - | - | `Stage 19 / 21` | `conf_score` | **`X`** (`country_iso2`) | `DOUBLE` |
| `10. local_nuisances_cfg.csv` | `Res 12` (`Halo R8`) | - | `nuisance_kind` | `geom_measurement` | - | `k=3` (`R8`) | `fallback_max` | - | - | `DOUBLE (m)` |
| `11. daas_variables_cfg.csv` | `Res 12 / 10 / 9` | - | `var_family` | `formula_rule_enum` | - | `Ring-1 / Ring-3` | `aggregation_scope` | `conf_weight` | - | `DOUBLE [0..100]` |
| `12. brands_affluence_cfg.csv` | `Res 12 / 10 / 9` | - | `fallback_cat` | `word-boundary rx` | - | - | - | **`X`** (`score`, `gw`) | **`X`** (`country_iso2`) | `affluence_tier` |
| `13. pyramid_strata_nms_cfg.csv` | **`X`** (`L1..L3`) | **`X`** (`S1..S3`) | **`X`** (`pole_stratum`) | `Ring-3 + NMS k=3` | **`X`** (`s:m`) | **`X`** (`q + m`) | `ring_k = 3` | **`X`** (`1.0|0.7|0.4|0.2`) | **`X`** (`tau`, `rural_max`) | `elected_poles` |
| `14. routing_tuples_cfg.csv` | **`X`** (`Res 12..9`) | **`X`** (`5` strates) | **`X`** (`27` `quota_group`) | `entry_strategy` | **`X`** (`s:m`) | **`X`** (`q + m`) | `tiers R1/R2/R3` | - | `is_macro` | `0D / 1D / 2D` |
| `15. targets_0d_hygiene_cfg.csv` | `Res 11 / 12` | `S0_POLE` | `tuple_slug` | `corrob/regex` | - | - | `Stage 31/38/52` | - | **`X`** (`country_iso2`) | `BOOLEAN` |
| `16. wide_daas_kpis_cfg.csv` | **`X`** (`L0..L3`) | **`X`** (`5` strates) | **`X`** (`target_group`) | **`X`** (`11` familles) | **`X`** (`mode`) | **`X`** (`k=1,2,3`) | `fallback_num/den` | `Hansen / Scale` | - | **`X`** (`SMALLINT/DOUBLE`) |
| `17. wide_isochrone_tuples_cfg.csv` | **`X`** (`L0..L3`) | **`X`** (`5` strates + `MACRO`) | **`X`** (`9` `macro_cat_*`) | `dedup_rule_enum` | **`X`** (`4` modes) | - | **`X`** (`local` vs `c:d`) | `entity_weight` | `min_footprint` | **`X`** (`BOOLEAN/INTEGER`) |
| `18. macro_feature_groups_cfg.csv` | `L0..L3` | `MACRO_GROUP` | **`X`** (`9` `macro_cat_*`) | `contours_min_m` | **`X`** (`4` modes) | - | **`X`** (`c:d` / `OFF`) | - | **`X`** (`country_iso2`) | `BOOLEAN` |
| `19. gtfs_sources_cfg.csv` | `L0` | - | `operator_name` | `rail_fallback_mode` | `transit` | - | `release/fallback` | - | **`X`** (`country_iso2`) | `1:1_OP` |
| `20. gtfs_route_types_cfg.csv` | `L0` | - | `category` | `route_type_code` | `tram/metro/rail/bus` | - | `stop/route_label` | - | - | `1:1_CODE` |
| `21. valhalla_routing_profiles_cfg.csv` | `Res 8 / 9` | - | `valhalla_costing` | `is_matrix_routable` | **`X`** (`4` modes) | - | `contours_pipe` | `costing_opt` | `date_time_type` | `isochrones_res9` |
| `22. gtfs_prune_polygons_cfg.csv` | `L0` (`INFRA`) | - | `prune_polygon_scope` | `polygon_wkt` | `transit` | - | `spatial prune` | - | **`X`** (`country_iso2`) | `WKT POLYGON` |
| `23. gtfs_profiles_cfg.csv` | `Res 9` (`INFRA`) | - | `profile_id` | `stop_times_window` | `multimodal` | - | `date/time/cal` | - | **`X`** (`country_iso2`) | `infra_v3 profile` |
| `24. perimeters_toi_cfg.csv` | `TOI + Halo` | - | `toi_slug` | `metric_crs` | `hub/probe` | - | `halo_buffer_km` | - | **`X`** (`active_countries`) | `EPSG:3812/3035` |
| `25. osm_sources_cfg.csv` | `L0` (`INFRA`) | - | `osm_bundle_id` | `merge_order` | `road+transit` | - | `osmium merge` | - | **`X`** (`country_iso2`) | `multi-PBF` |

---

## 4. Portée Multi-Pays `country_iso2`, Surcharges Time Capsule & Garde-Fous *Fail-Fast* (`[GLOBAL-ARC-4]`, `[GLOBAL-ARC-25]`, `[GLOBAL-ARC-30]`, `[REG-VAL-08]`)

### 4.1. Convention Multi-Pays `country_iso2` & Filtrage `global.active_countries`
- **`12` CSV à colonne `country_iso2`** validée par regex `^\*|[A-Z]{2}$` (`division_levels_cfg.csv`, `street_lexical_rules_cfg.csv`, `facade_snapping_cfg.csv`, `poi_to_building_cat_cfg.csv`, `building_3d_rules_cfg.csv`, `brands_affluence_cfg.csv`, `targets_0d_hygiene_cfg.csv`, `macro_feature_groups_cfg.csv`, `gtfs_sources_cfg.csv`, `gtfs_prune_polygons_cfg.csv`, `gtfs_profiles_cfg.csv`, `osm_sources_cfg.csv`), complétés par **`perimeters_toi_cfg.csv`** (`active_countries_pipe` & `default_country_iso2`).
- **Filtrage dynamique centralisé** : `RelationIntrospectionMixin.load_cfg_csv_to_temp_table()` (`core/mixins/base_processor/mixin_relation_introspection.py`), `GtfsQueriesMixin.load_gtfs_sources_cfg()` (`tools/mixins/build_transit_baseline/mixin_gtfs_queries.py`), `GtfsCatalogMixin` (`tools/mixins/build_transit_baseline/mixin_gtfs_catalog.py`) et `resolve_active_gtfs_profile()` (`core/utils/execution/exec_gtfs_profiles.py`) valident en Fail-Fast l'unicité de la clé primaire `col[0]` et le format `country_iso2`, puis ne chargent que les lignes dont `country_iso2` appartient à `global.active_countries` (par défaut `["*", "BE"]` dans `config/ini/01_global_routing_cube.ini`, étendu automatiquement par `perimeters_toi_cfg.csv` en mode transfrontalier, voir [Guide 26](docs/guides/26_activation_multi_pays_transfrontaliere.md)).

### 4.2. Consolidation & Surcharges Non-Destructives (`core/utils/time_capsule/capsule_csv_consolidator.py`)
Lors de l'appel à `freeze_run_artifacts(run_dir, config, version)` au démarrage du pipeline :
1. **`consolidate_run_csv_configs(run_dir, config)`** recense toutes les clés `<stage_id>.*_cfg_csv` actives dans `config`, lit chaque fichier source `config/csv/<name>_cfg.csv` en préservant ses lignes de commentaires `#`, et applique en mémoire les surcharges non-destructives déclarées sous la forme `<stage_id>.override.<row_key> = {"<col>": <val>}`.
2. **Validation *Fail-Fast* (`_apply_stage_csv_overrides`)** : toute clé de ligne inconnue ou colonne inconnue lève immédiatement une `KeyError` taguée `[GLOBAL-ARC-25]` (vérifié par `test_GLOBAL_ARC_04_strict_enforcement.py`).
3. **Gel dans `run_dir/csv/*_cfg.csv`** : le CSV consolidé est figé dans la capsule et `config['<stage_id>.*_cfg_csv']` est redirigé vers ce fichier, laissant les **25 fichiers SSOT** `config/csv/*.csv` **100 % intacts sur le disque**.

### 4.3. Graphe FK 25-CSV, Invariants `routing_stratum` & Traçabilité Multi-DAG
- **Pont `routing_stratum` (`_validate_routing_stratum_csv`)** : vérifie en Fail-Fast l'appartenance stricte à `_VALID_ROUTING_STRATA` et la cohérence interne des 5 CSV stratifiés (`routing_tuples_cfg.csv`, `pyramid_strata_nms_cfg.csv`, `wide_daas_kpis_cfg.csv`, `road_magnets_cfg.csv`, `wide_isochrone_tuples_cfg.csv`).
- **Validation croisée Stage 52 (`mixin_wide_res12_tuples.py`)** : vérifie la bijection `1:1` `wide_isochrone_tuples_cfg.csv <-> routing_tuples_cfg.csv` et la FK `wide_isochrone_tuples_cfg.macro_feature_group (hors 'NONE') -> macro_feature_groups_cfg.macro_feature_group`.
- **Audit statique pré-vol 25-CSV (`tools/mixins/audit_workspace/mixin_csv_sovereignty_auditor.py` & `mixin_exception_sig_auditor.py`)** : vérifie sur les **25 CSV** l'absence de colonne morte, l'interdiction AST/SQL de tout fallback silencieux (`.get()`, `or`, `TRY_CAST`/`COALESCE` sur `tmp_cfg_*`), l'unicité de la PK `col[0]`, le format `country_iso2`, l'intégralité du graphe FK inter-CSV (dont `targets_0d_hygiene_cfg -> routing_tuples_cfg`, `wide_isochrone_tuples_cfg.macro_feature_group -> macro_feature_groups_cfg`, `gtfs_profiles_cfg / gtfs_sources_cfg.prune_polygon_scope -> gtfs_prune_polygons_cfg`, `perimeters_toi_cfg.default_gtfs_profile -> gtfs_profiles_cfg` et `perimeters_toi_cfg.osm_bundle_id -> osm_sources_cfg`), la validité de `code_entrypoint`/`contract_ref` et l'appartenance de `source_stage` à `get_all_dag_stage_ids(cfg)` (`28` étapes : `20` `ISO` + `5` `INFRA` + `3` `OVERTURE`).
