-- core/sql/build_wide_feature_table_res12/01_selected_tuples_and_spine.sql
-- [REG-WIDE-01], [REG-WIDE-02] & [REG-VAL-08] Selects qualifying individual tuples + macro_feature_group columns and builds H3 Res 12 spine.

CREATE OR REPLACE TEMP TABLE tmp_wide12_selected_tuples AS
WITH raw_occurrences AS (
    SELECT entity_role::VARCHAR AS entity_role, tuple_slug::VARCHAR AS tuple_slug, entity_id::VARCHAR AS entity_id, h3_res9::BIGINT AS h3_res9, TRUE::BOOLEAN AS is_local_occ
    FROM {magnet_features_expr}
    WHERE entity_role IN ('BUILDING', 'LAND_USE', 'POI', 'TRANSIT_STOP') AND COALESCE(h3_res12, 0) > 0 AND COALESCE(primary_cat, 'unclassified') != 'unclassified'
      AND (tuple_slug NOT IN (SELECT DISTINCT TRIM(h.tuple_slug) FROM tmp_cfg_targets_0d_hygiene_52 h WHERE LOWER(TRIM(h.enabled)) = 'true' AND LOWER(TRIM(h.guard_in_wide_res12)) = 'true')
           OR NOT EXISTS (SELECT 1 FROM {targets_0d_expr}) OR entity_id IN (SELECT entity_id FROM {targets_0d_expr}))
    UNION ALL
    SELECT 'ROAD_SEGMENT'::VARCHAR AS entity_role, LOWER(REGEXP_REPLACE('road_' || road_class || '__' || road_subclass, '[^a-zA-Z0-9_]+', '_', 'g')) AS tuple_slug,
        segment_id::VARCHAR AS entity_id, h3_res9::BIGINT AS h3_res9, TRUE::BOOLEAN AS is_local_occ
    FROM {magnet_index_expr} WHERE h3_res12 IS NOT NULL AND h3_res12 > 0
    UNION ALL SELECT entity_role::VARCHAR, tuple_slug::VARCHAR, entity_id::VARCHAR, target_res9::BIGINT, FALSE::BOOLEAN FROM {targets_0d_expr}
    UNION ALL SELECT 'HIGHWAY_ACCESS'::VARCHAR, tuple_slug::VARCHAR, entity_id::VARCHAR, target_res9::BIGINT, FALSE::BOOLEAN FROM {targets_1d_expr}
    UNION ALL SELECT entity_role::VARCHAR, tuple_slug::VARCHAR, entity_id::VARCHAR, target_res9::BIGINT, FALSE::BOOLEAN FROM {targets_2d_s1_expr}
    UNION ALL SELECT entity_role::VARCHAR, tuple_slug::VARCHAR, entity_id::VARCHAR, target_res9::BIGINT, FALSE::BOOLEAN FROM {targets_2d_sn_expr}
),
tuple_stats AS (
    SELECT FIRST(entity_role) AS entity_role, tuple_slug, COUNT(DISTINCT entity_id)::BIGINT AS entity_cnt,
        COUNT(DISTINCT entity_id) FILTER (WHERE is_local_occ)::BIGINT AS local_cnt, COUNT(DISTINCT h3_res9)::BIGINT AS res9_cells_cnt,
        ROUND(COUNT(DISTINCT h3_res9) * 100.0 / NULLIF({tot_res9}, 0), 2)::DOUBLE AS footprint_pct
    FROM raw_occurrences WHERE tuple_slug IS NOT NULL AND tuple_slug != '' GROUP BY tuple_slug
),
routed_slugs AS (
    SELECT DISTINCT tuple_slug::VARCHAR AS tuple_slug FROM {targets_0d_expr} UNION SELECT DISTINCT tuple_slug::VARCHAR FROM {targets_1d_expr}
    UNION SELECT DISTINCT tuple_slug::VARCHAR FROM {targets_2d_s1_expr} UNION SELECT DISTINCT tuple_slug::VARCHAR FROM {targets_2d_sn_expr}
),
enriched_indiv AS (
    SELECT s.entity_role, s.tuple_slug, 'INDIVIDUAL_TUPLE'::VARCHAR AS feature_kind,
        CASE WHEN s.entity_role = 'ROAD_SEGMENT' THEN TRUE ELSE LOWER(TRIM(cfg.enabled)) = 'true' END AS is_enabled,
        (CASE WHEN s.entity_role = 'ROAD_SEGMENT' THEN TRUE ELSE LOWER(TRIM(cfg.emit_local_col)) = 'true' END AND s.local_cnt > 0)::BOOLEAN AS emit_local_col,
        (CASE WHEN s.entity_role = 'ROAD_SEGMENT' THEN FALSE ELSE LOWER(TRIM(cfg.emit_individual_iso_cols)) = 'true' END AND LOWER(TRIM(rt.enabled)) = 'true'
         AND CAST(TRIM(rt.knn_quota) AS INTEGER) > 0 AND (s.tuple_slug IN (SELECT tuple_slug FROM routed_slugs) OR NOT EXISTS (SELECT 1 FROM routed_slugs)))::BOOLEAN AS emit_individual_iso_cols,
        CASE WHEN s.entity_role = 'ROAD_SEGMENT' THEN 'NONE' ELSE TRIM(cfg.macro_feature_group) END::VARCHAR AS macro_feature_group,
        CASE WHEN s.entity_role = 'ROAD_SEGMENT' THEN {min_footprint_pct}
             WHEN CAST(TRIM(cfg.min_footprint_pct_override) AS DOUBLE) < 0.0 THEN {min_footprint_pct}
             ELSE CAST(TRIM(cfg.min_footprint_pct_override) AS DOUBLE) END AS eff_min_pct,
        CASE WHEN s.entity_role = 'ROAD_SEGMENT' THEN 'OFF' WHEN LOWER(TRIM(cfg.emit_individual_iso_cols)) = 'true' AND TRIM(rt.walk_s_m) = '0:0' THEN 'OFF' ELSE TRIM(cfg.walk_contours_min_m) END::VARCHAR AS walk_contours_min_m,
        CASE WHEN s.entity_role = 'ROAD_SEGMENT' THEN 'OFF' WHEN LOWER(TRIM(cfg.emit_individual_iso_cols)) = 'true' AND TRIM(rt.bike_s_m) = '0:0' THEN 'OFF' ELSE TRIM(cfg.bike_contours_min_m) END::VARCHAR AS bike_contours_min_m,
        CASE WHEN s.entity_role = 'ROAD_SEGMENT' THEN 'OFF' WHEN LOWER(TRIM(cfg.emit_individual_iso_cols)) = 'true' AND TRIM(rt.tc_s_m) = '0:0' THEN 'OFF' ELSE TRIM(cfg.tc_contours_min_m) END::VARCHAR AS tc_contours_min_m,
        CASE WHEN s.entity_role = 'ROAD_SEGMENT' THEN 'OFF' WHEN LOWER(TRIM(cfg.emit_individual_iso_cols)) = 'true' AND TRIM(rt.auto_s_m) = '0:0' THEN 'OFF' ELSE TRIM(cfg.auto_contours_min_m) END::VARCHAR AS auto_contours_min_m,
        s.entity_cnt, s.footprint_pct
    FROM tuple_stats s LEFT JOIN tmp_cfg_wide_isochrone_tuples_52 cfg ON s.tuple_slug = TRIM(cfg.tuple_slug)
    LEFT JOIN tmp_cfg_routing_tuples_52 rt ON s.tuple_slug = TRIM(rt.tuple_slug) AND TRIM(cfg.routing_stratum) = TRIM(rt.routing_stratum)
),
qualifying_indiv AS (
    SELECT entity_role, tuple_slug, feature_kind, emit_local_col, emit_individual_iso_cols, macro_feature_group, walk_contours_min_m, bike_contours_min_m, tc_contours_min_m, auto_contours_min_m, entity_cnt, footprint_pct
    FROM enriched_indiv WHERE is_enabled AND (emit_local_col OR emit_individual_iso_cols) AND footprint_pct >= eff_min_pct
),
macro_groups AS (
    SELECT 'MACRO_GROUP'::VARCHAR AS entity_role, macro_feature_group AS tuple_slug, 'MACRO_GROUP'::VARCHAR AS feature_kind,
        BOOL_OR(emit_local_col)::BOOLEAN AS emit_local_col, TRUE AS emit_individual_iso_cols, macro_feature_group,
        CASE WHEN macro_feature_group IN ('macro_cat_highway_access', 'macro_cat_urban_core') THEN 'OFF' ELSE '5:400|10:800|15:1200' END::VARCHAR AS walk_contours_min_m,
        CASE WHEN macro_feature_group = 'macro_cat_highway_access' THEN 'OFF' ELSE '5:1500|10:3000|15:4500' END::VARCHAR AS bike_contours_min_m,
        CASE WHEN macro_feature_group IN ('macro_cat_highway_access', 'macro_cat_restaurant_all', 'macro_cat_quarter_commercial') THEN 'OFF' ELSE '15:5000|30:12000' END::VARCHAR AS tc_contours_min_m,
        '5:3000|10:6000|15:10000'::VARCHAR AS auto_contours_min_m, SUM(entity_cnt)::BIGINT AS entity_cnt, MAX(footprint_pct)::DOUBLE AS footprint_pct
    FROM enriched_indiv WHERE is_enabled AND macro_feature_group IS NOT NULL AND macro_feature_group != 'NONE' GROUP BY macro_feature_group
),
combined AS (SELECT * FROM qualifying_indiv UNION ALL SELECT * FROM macro_groups)
SELECT (row_number() OVER (ORDER BY CASE WHEN feature_kind = 'INDIVIDUAL_TUPLE' THEN 0 ELSE 1 END ASC, entity_role ASC, footprint_pct DESC, tuple_slug ASC) - 1)::INTEGER AS slug_idx, *
FROM combined ORDER BY slug_idx ASC;

CREATE OR REPLACE TEMP TABLE tmp_wide12_spine AS
SELECT (row_number() OVER (ORDER BY h3_res12 ASC) - 1)::INTEGER AS r12_idx,
    h3_res12::BIGINT AS h3_res12, h3_res11::BIGINT AS h3_res11, h3_res9::BIGINT AS h3_res9, h3_res8::BIGINT AS h3_res8, div_hash_id::BIGINT AS div_hash_id,
    COALESCE(has_tram, FALSE)::BOOLEAN AS has_route_tram, COALESCE(has_bus, FALSE)::BOOLEAN AS has_route_bus,
    COALESCE(n_buildings, 0)::INTEGER AS total_local_buildings_count, COALESCE(n_house_numbers, 0)::INTEGER AS total_local_house_numbers_count,
    COALESCE(n_bosa_units, 0)::INTEGER AS total_local_bosa_units_count, COALESCE(n_addresses, 0)::INTEGER AS total_local_addresses_count,
    COALESCE(n_pois, 0)::INTEGER AS total_local_pois_count
FROM {magnet_index_expr} WHERE h3_res12 IS NOT NULL AND h3_res12 > 0 ORDER BY r12_idx ASC;
