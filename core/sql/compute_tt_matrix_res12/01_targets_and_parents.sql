-- core/sql/compute_tt_matrix_res12/01_targets_and_parents.sql
-- VERSION ID: 07
-- [REG-VAL-05], [REG-VAL-06], [GLOBAL-ARC-10], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] 1NF H3 Res 12 road magnets and unified targets (31..34 + 18/19 fallback).

CREATE OR REPLACE TEMP TABLE tmp_tt_origins_r11 AS
SELECT
    o.origin_res11::BIGINT AS origin_res11,
    o.anchor_res12::BIGINT AS anchor_res12,
    COALESCE(NULLIF(o.h3_res9, 0), h3_to_parent_macro(o.origin_res11, 9))::BIGINT AS h3_res9,
    o.x_3812::DOUBLE AS x_3812, o.y_3812::DOUBLE AS y_3812,
    o.lon::DOUBLE AS lon, o.lat::DOUBLE AS lat
FROM {origins_res11_expr} o
WHERE o.origin_res11 IS NOT NULL AND o.origin_res11 > 0;

CREATE OR REPLACE TEMP TABLE tmp_tt_road_magnets AS
SELECT
    m.h3_res12::BIGINT AS h3_res12,
    m.h3_res11::BIGINT AS h3_res11,
    COALESCE(NULLIF(m.h3_res9, 0), h3_to_parent_macro(m.h3_res12, 9))::BIGINT AS h3_res9,
    COALESCE(NULLIF(m.h3_res8, 0), h3_to_parent_macro(m.h3_res12, 8))::BIGINT AS h3_res8,
    COALESCE(m.street_fr, 'UNKNOWN')::VARCHAR AS street_fr,
    COALESCE(m.road_class, 'residential')::VARCHAR AS road_class,
    COALESCE(n.dist_motorway_track_m, m.dist_motorway_track_m, 5000.0)::DOUBLE AS dist_motorway_track_m,
    COALESCE(n.dist_primary_track_m, m.dist_primary_track_m, 3000.0)::DOUBLE AS dist_primary_track_m,
    COALESCE(n.dist_rail_track_m, m.dist_rail_track_m, 2000.0)::DOUBLE AS dist_rail_track_m,
    COALESCE(n.dist_tram_track_m, m.dist_tram_track_m, 1500.0)::DOUBLE AS dist_tram_track_m,
    COALESCE(n.dist_park_perim_m, m.dist_park_perim_m, 1500.0)::DOUBLE AS dist_park_perim_m,
    COALESCE(n.dist_campus_perim_m, m.dist_campus_perim_m, 2000.0)::DOUBLE AS dist_campus_perim_m,
    ST_X(ST_Centroid(m.geometry))::DOUBLE AS x_3812,
    ST_Y(ST_Centroid(m.geometry))::DOUBLE AS y_3812,
    ST_X(ST_Transform(ST_Centroid(m.geometry), 'EPSG:3812', 'OGC:CRS84', true))::DOUBLE AS lon,
    ST_Y(ST_Transform(ST_Centroid(m.geometry), 'EPSG:3812', 'OGC:CRS84', true))::DOUBLE AS lat,
    ROUND(COALESCE(om.d_orig_offset_m, 0.0), 1)::DOUBLE AS dist_to_parent_anchor_m
FROM {magnet_index_expr} m
LEFT JOIN {nuisances_expr} n ON m.h3_res12 = n.h3_res12
LEFT JOIN {origin_map_expr} om ON m.h3_res12 = om.h3_res12
WHERE m.h3_res12 IS NOT NULL AND m.h3_res12 > 0;

CREATE OR REPLACE TEMP TABLE tmp_tt_entity_targets AS
WITH raw_targets AS (
    SELECT u.entity_id::VARCHAR AS entity_id, u.tuple_slug::VARCHAR AS tuple_slug,
        COALESCE(u.label, u.tuple_slug)::VARCHAR AS label,
        COALESCE(NULLIF(o.anchor_res12, 0), h3_latlng_to_cell_udf(u.lat, u.lon, 12))::BIGINT AS target_res12,
        u.x_3812::DOUBLE AS x_3812, u.y_3812::DOUBLE AS y_3812
    FROM (
        SELECT entity_id, tuple_slug, label, target_res11 AS anchor_res11, x_3812, y_3812, lon, lat FROM {targets_0d_expr}
        UNION ALL
        SELECT entity_id, tuple_slug, tuple_slug AS label, target_res11 AS anchor_res11, x_3812, y_3812, lon, lat FROM {targets_1d_expr}
        UNION ALL
        SELECT entity_id, tuple_slug, label, anchor_res11, x_3812, y_3812, lon, lat FROM {targets_2d_s1_expr}
        UNION ALL
        SELECT entity_id, tuple_slug, label, anchor_res11, x_3812, y_3812, lon, lat FROM {targets_2d_sn_expr}
    ) u
    LEFT JOIN tmp_tt_origins_r11 o ON u.anchor_res11 = o.origin_res11
    UNION ALL
    SELECT f.entity_id::VARCHAR AS entity_id, f.tuple_slug::VARCHAR AS tuple_slug,
        COALESCE(f.name_fr, f.name_nl, f.tuple_slug)::VARCHAR AS label,
        m.h3_res12 AS target_res12, m.x_3812, m.y_3812
    FROM {magnet_features_expr} f
    JOIN tmp_tt_road_magnets m ON f.h3_res12 = m.h3_res12
    WHERE COALESCE(f.primary_cat, '') != 'green_space_unnamed'
    UNION ALL
    SELECT h.entity_id::VARCHAR AS entity_id, h.target_slug::VARCHAR AS tuple_slug,
        h.target_slug::VARCHAR AS label, h.target_res12::BIGINT AS target_res12,
        h.x_3812::DOUBLE AS x_3812, h.y_3812::DOUBLE AS y_3812
    FROM {hw_targets_expr} h
),
classified AS (
    SELECT target_res12, tuple_slug, entity_id, FIRST(label) AS label, FIRST(x_3812) AS x_3812, FIRST(y_3812) AS y_3812,
        CASE
            WHEN starts_with(tuple_slug, 'lu_park__') OR starts_with(tuple_slug, 'lu_recreation__') OR starts_with(tuple_slug, 'poi_park__') THEN 'park'
            WHEN starts_with(tuple_slug, 'lu_education__') OR starts_with(tuple_slug, 'bld_education__') OR tuple_slug IN ('poi_education__school', 'poi_education__college_university') THEN 'campus'
            WHEN tuple_slug IN ('poi_food_and_beverage_store__grocery_store', 'poi_supermarket__supermarket', 'poi_convenience_store__convenience_store') THEN 'grocery'
            WHEN tuple_slug IN ('poi_pharmacy_and_drug_store__pharmacy', 'poi_pharmacy__pharmacy', 'poi_pharmacy__pharmacy_and_drug_store', 'bld_medical__pharmacy_and_drug_store') THEN 'pharmacy'
            WHEN starts_with(tuple_slug, 'stop_') AND (ends_with(tuple_slug, '__stop_tram') OR ends_with(tuple_slug, '__stop_metro')) THEN 'tram_stop'
            WHEN starts_with(tuple_slug, 'stop_') AND ends_with(tuple_slug, '__stop_bus') THEN 'bus_stop'
            WHEN (starts_with(tuple_slug, 'stop_') AND ends_with(tuple_slug, '__stop_rail')) OR tuple_slug = 'lu_transportation__railway' THEN 'sncb_rail'
            WHEN tuple_slug IN ('poi_government_office__town_hall', 'poi_government_office__government_office') THEN 'town_hall'
            WHEN tuple_slug IN ('poi_hospital__hospital', 'lu_medical__hospital', 'bld_medical__hospital') THEN 'hospital'
            WHEN tuple_slug IN ('highway_motorway_onramp', 'highway_motorway_axis') THEN 'motorway_onramp'
            WHEN tuple_slug = 'highway_primary_road' THEN 'primary_road'
            WHEN tuple_slug = 'highway_secondary_road' THEN 'secondary_road'
            ELSE NULL
        END::VARCHAR AS cat_key,
        (tuple_slug IN (
            'poi_food_and_beverage_store__grocery_store', 'poi_convenience_store__convenience_store',
            'poi_casual_eatery__bakery', 'poi_restaurant__restaurant', 'poi_supermarket__supermarket'
        ))::BOOLEAN AS is_food_slug
    FROM raw_targets WHERE target_res12 IS NOT NULL AND target_res12 > 0
    GROUP BY 1, 2, 3
)
SELECT
    target_res12, tuple_slug, entity_id,
    DENSE_RANK() OVER (ORDER BY entity_id ASC)::INTEGER AS entity_idx,
    cat_key, is_food_slug, label, x_3812, y_3812
FROM classified;
