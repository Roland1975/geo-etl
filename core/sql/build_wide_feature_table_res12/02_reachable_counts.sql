-- core/sql/build_wide_feature_table_res12/02_reachable_counts.sql
-- VERSION ID: 05
-- [REG-WIDE-01], [REG-WIDE-02], [REG-VAL-08], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] Physical local entities (tmp_wide12_local_entities) vs routed/diffuse isochrone targets (tmp_wide12_entity_res12_targets).

CREATE OR REPLACE TEMP TABLE tmp_wide12_origins_r11 AS
SELECT origin_res11::BIGINT AS origin_res11, anchor_res12::BIGINT AS anchor_res12
FROM {origins_res11_expr} WHERE origin_res11 IS NOT NULL AND origin_res11 > 0;

CREATE OR REPLACE TEMP TABLE tmp_wide12_local_entities AS
WITH raw_local AS (
    SELECT f.h3_res12::BIGINT AS target_res12, f.tuple_slug::VARCHAR AS tuple_slug, f.entity_id::VARCHAR AS entity_id
    FROM {magnet_features_expr} f
    WHERE f.h3_res12 IS NOT NULL AND f.h3_res12 > 0
      AND (f.tuple_slug NOT IN ('poi_hospital__hospital', 'poi_government_office__town_hall', 'poi_government_office__government_office', 'poi_food_and_beverage_store__grocery_store')
           OR NOT EXISTS (SELECT 1 FROM {targets_0d_expr}) OR f.entity_id IN (SELECT entity_id FROM {targets_0d_expr}))
    UNION ALL
    SELECT m.h3_res12::BIGINT AS target_res12,
        LOWER(REGEXP_REPLACE('road_' || m.road_class || '__' || m.road_subclass, '[^a-zA-Z0-9_]+', '_', 'g')) AS tuple_slug,
        m.segment_id::VARCHAR AS entity_id
    FROM {magnet_index_expr} m WHERE m.h3_res12 IS NOT NULL AND m.h3_res12 > 0
),
dedup_local AS (
    SELECT DISTINCT target_res12, tuple_slug, entity_id, DENSE_RANK() OVER (ORDER BY entity_id ASC)::INTEGER AS entity_idx
    FROM raw_local WHERE target_res12 > 0 AND entity_id IS NOT NULL
),
local_indiv AS (
    SELECT dl.target_res12, st.slug_idx::SMALLINT AS slug_idx, dl.entity_idx
    FROM dedup_local dl JOIN tmp_wide12_selected_tuples st ON dl.tuple_slug = st.tuple_slug AND st.feature_kind = 'INDIVIDUAL_TUPLE'
),
local_macro AS (
    SELECT dl.target_res12, st_m.slug_idx::SMALLINT AS slug_idx, dl.entity_idx
    FROM dedup_local dl LEFT JOIN tmp_cfg_wide_isochrone_tuples_52 cfg ON dl.tuple_slug = TRIM(cfg.tuple_slug)
    JOIN tmp_wide12_selected_tuples st_m ON st_m.feature_kind = 'MACRO_GROUP'
     AND st_m.tuple_slug = COALESCE(NULLIF(TRIM(cfg.macro_feature_group), ''),
            CASE WHEN dl.tuple_slug LIKE '%pharmacy%' OR dl.tuple_slug LIKE '%hospital%' OR dl.tuple_slug LIKE '%medical%' OR dl.tuple_slug LIKE '%clinic%' OR dl.tuple_slug LIKE '%doctor%' THEN 'macro_cat_healthcare'
                 WHEN starts_with(dl.tuple_slug, 'lu_park__') OR starts_with(dl.tuple_slug, 'lu_recreation__') OR starts_with(dl.tuple_slug, 'poi_park__') THEN 'macro_cat_park'
                 WHEN dl.tuple_slug LIKE '%grocery%' OR dl.tuple_slug LIKE '%supermarket%' OR dl.tuple_slug LIKE '%bakery%' OR contains(dl.tuple_slug, 'convenience_store') THEN 'macro_cat_grocery'
                 WHEN dl.tuple_slug LIKE '%restaurant%' OR dl.tuple_slug LIKE '%cafe%' OR dl.tuple_slug LIKE '%eatery%' THEN 'macro_cat_restaurant_all'
                 WHEN dl.tuple_slug LIKE '%school%' OR dl.tuple_slug LIKE '%education%' OR dl.tuple_slug LIKE '%university%' OR dl.tuple_slug LIKE '%college%' THEN 'macro_cat_education'
                 WHEN starts_with(dl.tuple_slug, 'stop_') THEN 'macro_cat_public_transit' WHEN starts_with(dl.tuple_slug, 'highway_') THEN 'macro_cat_highway_access' ELSE 'NONE' END)
)
SELECT DISTINCT target_res12, slug_idx, entity_idx FROM (SELECT * FROM local_indiv UNION ALL SELECT * FROM local_macro)
ORDER BY target_res12 ASC, slug_idx ASC, entity_idx ASC;

CREATE OR REPLACE TEMP TABLE tmp_wide12_entity_res12_targets AS
WITH nms_poles AS (
    SELECT p.pole_id::VARCHAR AS entity_id, p.pole_stratum_slug::VARCHAR AS tuple_slug, p.target_res11::BIGINT AS target_res11,
        p.lon::DOUBLE AS lon, p.lat::DOUBLE AS lat, COALESCE(NULLIF(o.anchor_res12, 0), h3_latlng_to_cell_udf(p.lat, p.lon, 12))::BIGINT AS target_res12,
        GREATEST(1, COALESCE(p.entity_count_in_ring3, 1))::INTEGER AS entity_weight
    FROM {elected_poles_expr} p LEFT JOIN tmp_wide12_origins_r11 o ON p.target_res11 = o.origin_res11 WHERE p.target_res11 > 0
    UNION ALL
    SELECT t.entity_id::VARCHAR AS entity_id, t.tuple_slug::VARCHAR AS tuple_slug, t.target_res11::BIGINT AS target_res11,
        t.lon::DOUBLE AS lon, t.lat::DOUBLE AS lat, COALESCE(NULLIF(o.anchor_res12, 0), h3_latlng_to_cell_udf(t.lat, t.lon, 12))::BIGINT AS target_res12, 1::INTEGER AS entity_weight
    FROM {targets_0d_expr} t LEFT JOIN tmp_wide12_origins_r11 o ON t.target_res11 = o.origin_res11
    WHERE t.entity_role = 'NMS_POLE' AND NOT EXISTS (SELECT 1 FROM {elected_poles_expr})
),
diffuse_r11 AS (
    SELECT DISTINCT COALESCE(NULLIF(f.h3_res11, 0), h3_to_parent_macro(f.h3_res12, 11))::BIGINT AS f_res11,
        h3_cell_to_lat_udf(COALESCE(NULLIF(f.h3_res11, 0), h3_to_parent_macro(f.h3_res12, 11))) AS f_lat,
        h3_cell_to_lng_udf(COALESCE(NULLIF(f.h3_res11, 0), h3_to_parent_macro(f.h3_res12, 11))) AS f_lon,
        TRIM(rt.quota_group_slug)::VARCHAR AS quota_group_slug
    FROM {magnet_features_expr} f JOIN tmp_cfg_routing_tuples_52 rt ON f.tuple_slug = TRIM(rt.tuple_slug)
    WHERE f.h3_res12 > 0 AND TRIM(rt.routing_stratum) IN ('STRATUM_1_PROXIMITY_R11', 'STRATUM_2_QUARTER_R10', 'STRATUM_3_CATCHMENT_R9')
),
r11_pole_map AS (
    SELECT d.f_res11, d.quota_group_slug, p.target_res12
    FROM diffuse_r11 d JOIN nms_poles p ON p.tuple_slug = d.quota_group_slug
      AND (h3_to_parent_macro(p.target_res11, 7) = h3_to_parent_macro(d.f_res11, 7) OR (ABS(p.lat - d.f_lat) <= 0.25 AND ABS(p.lon - d.f_lon) <= 0.35))
    QUALIFY row_number() OVER (PARTITION BY d.f_res11, d.quota_group_slug ORDER BY
        (h3_to_parent_macro(p.target_res11, 7) = h3_to_parent_macro(d.f_res11, 7)) DESC, (p.target_res11 = d.f_res11) DESC,
        (p.lat - d.f_lat)*(p.lat - d.f_lat) + (p.lon - d.f_lon)*(p.lon - d.f_lon) ASC, p.target_res12 ASC) = 1
),
all_iso_entities AS (
    SELECT COALESCE(NULLIF(o.anchor_res12, 0), h3_latlng_to_cell_udf(u.lat, u.lon, 12))::BIGINT AS target_res12,
        u.tuple_slug::VARCHAR AS tuple_slug, u.entity_id::VARCHAR AS entity_id, 1::INTEGER AS entity_weight, FALSE::BOOLEAN AS is_nms_pole
    FROM (
        SELECT entity_id, tuple_slug, target_res11 AS anchor_res11, lon, lat FROM {targets_0d_expr} WHERE entity_role != 'NMS_POLE'
        UNION ALL SELECT entity_id, tuple_slug, target_res11 AS anchor_res11, lon, lat FROM {targets_1d_expr}
        UNION ALL SELECT entity_id, tuple_slug, anchor_res11, lon, lat FROM {targets_2d_s1_expr}
        UNION ALL SELECT entity_id, tuple_slug, anchor_res11, lon, lat FROM {targets_2d_sn_expr}
    ) u LEFT JOIN tmp_wide12_origins_r11 o ON u.anchor_res11 = o.origin_res11
    UNION ALL
    SELECT f.h3_res12::BIGINT AS target_res12, f.tuple_slug::VARCHAR AS tuple_slug, f.entity_id::VARCHAR AS entity_id, 1::INTEGER AS entity_weight, FALSE::BOOLEAN AS is_nms_pole
    FROM {magnet_features_expr} f WHERE f.h3_res12 > 0 AND NOT EXISTS (SELECT 1 FROM {targets_0d_expr})
    UNION ALL SELECT target_res12, tuple_slug, entity_id, entity_weight, TRUE::BOOLEAN AS is_nms_pole FROM nms_poles
    UNION ALL
    SELECT COALESCE(pm.target_res12, NULLIF(o_self.anchor_res12, 0), f.h3_res12)::BIGINT AS target_res12,
        f.tuple_slug::VARCHAR AS tuple_slug, f.entity_id::VARCHAR AS entity_id, 1::INTEGER AS entity_weight, FALSE::BOOLEAN AS is_nms_pole
    FROM {magnet_features_expr} f JOIN tmp_cfg_routing_tuples_52 rt ON f.tuple_slug = TRIM(rt.tuple_slug)
    LEFT JOIN r11_pole_map pm ON COALESCE(NULLIF(f.h3_res11, 0), h3_to_parent_macro(f.h3_res12, 11)) = pm.f_res11 AND TRIM(rt.quota_group_slug) = pm.quota_group_slug
    LEFT JOIN tmp_wide12_origins_r11 o_self ON COALESCE(NULLIF(f.h3_res11, 0), h3_to_parent_macro(f.h3_res12, 11)) = o_self.origin_res11
    WHERE f.h3_res12 > 0 AND TRIM(rt.routing_stratum) IN ('STRATUM_1_PROXIMITY_R11', 'STRATUM_2_QUARTER_R10', 'STRATUM_3_CATCHMENT_R9')
),
dedup_entities AS (
    SELECT target_res12, tuple_slug, entity_id, MAX(entity_weight)::INTEGER AS entity_weight, BOOL_OR(is_nms_pole) AS is_nms_pole,
        DENSE_RANK() OVER (ORDER BY entity_id ASC)::INTEGER AS entity_idx
    FROM all_iso_entities WHERE target_res12 IS NOT NULL AND target_res12 > 0 AND entity_id IS NOT NULL GROUP BY 1, 2, 3
),
indiv_links AS (
    SELECT de.target_res12, st.slug_idx::SMALLINT AS slug_idx, de.entity_idx, de.entity_weight
    FROM dedup_entities de JOIN tmp_wide12_selected_tuples st ON de.tuple_slug = st.tuple_slug AND st.feature_kind = 'INDIVIDUAL_TUPLE'
),
macro_links AS (
    SELECT de.target_res12, st_m.slug_idx::SMALLINT AS slug_idx, de.entity_idx, 1::INTEGER AS entity_weight
    FROM dedup_entities de LEFT JOIN tmp_cfg_wide_isochrone_tuples_52 cfg ON de.tuple_slug = TRIM(cfg.tuple_slug)
    JOIN tmp_wide12_selected_tuples st_m ON st_m.feature_kind = 'MACRO_GROUP' AND NOT de.is_nms_pole
     AND st_m.tuple_slug = COALESCE(NULLIF(TRIM(cfg.macro_feature_group), ''),
            CASE WHEN de.tuple_slug LIKE '%pharmacy%' OR de.tuple_slug LIKE '%hospital%' OR de.tuple_slug LIKE '%medical%' OR de.tuple_slug LIKE '%clinic%' OR de.tuple_slug LIKE '%doctor%' THEN 'macro_cat_healthcare'
                 WHEN starts_with(de.tuple_slug, 'lu_park__') OR starts_with(de.tuple_slug, 'lu_recreation__') OR starts_with(de.tuple_slug, 'poi_park__') THEN 'macro_cat_park'
                 WHEN de.tuple_slug LIKE '%grocery%' OR de.tuple_slug LIKE '%supermarket%' OR de.tuple_slug LIKE '%bakery%' OR contains(de.tuple_slug, 'convenience_store') THEN 'macro_cat_grocery'
                 WHEN de.tuple_slug LIKE '%restaurant%' OR de.tuple_slug LIKE '%cafe%' OR de.tuple_slug LIKE '%eatery%' THEN 'macro_cat_restaurant_all'
                 WHEN de.tuple_slug LIKE '%school%' OR de.tuple_slug LIKE '%education%' OR de.tuple_slug LIKE '%university%' OR de.tuple_slug LIKE '%college%' THEN 'macro_cat_education'
                 WHEN starts_with(de.tuple_slug, 'stop_') THEN 'macro_cat_public_transit' WHEN starts_with(de.tuple_slug, 'highway_') THEN 'macro_cat_highway_access' ELSE 'NONE' END)
)
SELECT target_res12, slug_idx, entity_idx, MAX(entity_weight)::INTEGER AS entity_weight
FROM (SELECT * FROM indiv_links UNION ALL SELECT * FROM macro_links)
GROUP BY 1, 2, 3 ORDER BY target_res12 ASC, slug_idx ASC, entity_idx ASC;
