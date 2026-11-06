-- core/sql/build_wide_feature_table_res12/01_selected_tuples_and_spine.sql
-- VERSION ID: 01
-- [REG-WIDE-01] Selects qualifying (subtype+class) tuples >= min_footprint_pct and builds H3 Res 12 spine.

CREATE OR REPLACE TEMP TABLE tmp_wide12_selected_tuples AS
WITH feat_tuples AS (
    SELECT entity_role, primary_cat, secondary_cat, tuple_slug,
        COUNT(*)::BIGINT AS entity_cnt, COUNT(DISTINCT h3_res9)::BIGINT AS res9_cells_cnt,
        ROUND(COUNT(DISTINCT h3_res9) * 100.0 / NULLIF({tot_res9}, 0), 2) AS footprint_pct
    FROM {magnet_features_expr}
    WHERE entity_role IN ('BUILDING', 'LAND_USE', 'POI', 'TRANSIT_STOP')
      AND COALESCE(primary_cat, 'unclassified') != 'unclassified'
    GROUP BY 1, 2, 3, 4
),
road_tuples AS (
    SELECT 'ROAD_SEGMENT'::VARCHAR AS entity_role, road_class AS primary_cat, road_subclass AS secondary_cat,
        LOWER(REGEXP_REPLACE('road_' || road_class || '__' || road_subclass, '[^a-zA-Z0-9_]+', '_', 'g')) AS tuple_slug,
        COUNT(DISTINCT segment_id)::BIGINT AS entity_cnt, COUNT(DISTINCT h3_res9)::BIGINT AS res9_cells_cnt,
        ROUND(COUNT(DISTINCT h3_res9) * 100.0 / NULLIF({tot_res9}, 0), 2) AS footprint_pct
    FROM {magnet_index_expr} GROUP BY 1, 2, 3, 4
),
combined AS (SELECT * FROM feat_tuples UNION ALL SELECT * FROM road_tuples)
SELECT (row_number() OVER (ORDER BY entity_role ASC, footprint_pct DESC, tuple_slug ASC) - 1)::INTEGER AS slug_idx, *
FROM combined WHERE footprint_pct >= {min_footprint_pct} ORDER BY slug_idx ASC;

CREATE OR REPLACE TEMP TABLE tmp_wide12_spine AS
SELECT (row_number() OVER (ORDER BY h3_res12 ASC) - 1)::INTEGER AS r12_idx,
    h3_res12::BIGINT AS h3_res12, h3_res11::BIGINT AS h3_res11,
    h3_res9::BIGINT AS h3_res9, h3_res8::BIGINT AS h3_res8, div_hash_id::BIGINT AS div_hash_id,
    COALESCE(has_tram, FALSE)::BOOLEAN AS has_route_tram, COALESCE(has_bus, FALSE)::BOOLEAN AS has_route_bus,
    COALESCE(n_buildings, 0)::INTEGER AS total_local_buildings_count,
    COALESCE(n_house_numbers, 0)::INTEGER AS total_local_house_numbers_count,
    COALESCE(n_bosa_units, 0)::INTEGER AS total_local_bosa_units_count,
    COALESCE(n_addresses, 0)::INTEGER AS total_local_addresses_count,
    COALESCE(n_pois, 0)::INTEGER AS total_local_pois_count
FROM {magnet_index_expr} WHERE h3_res12 IS NOT NULL AND h3_res12 > 0 ORDER BY r12_idx ASC;
