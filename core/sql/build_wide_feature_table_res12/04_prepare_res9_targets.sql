-- core/sql/build_wide_feature_table_res12/04_prepare_res9_targets.sql
-- VERSION ID: 01
-- [REG-WIDE-01], [REG-VAL-12], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] Uncensored K=inf Res 9 target catalog split into single-cell (n_r9=1) and multi-cell (n_r9>1) tables.

CREATE OR REPLACE TEMP TABLE tmp_wide12_res9_base AS
WITH nms_poles AS (
    SELECT p.pole_id::VARCHAR AS entity_id, p.pole_stratum_slug::VARCHAR AS tuple_slug,
        COALESCE(NULLIF(p.target_res9, 0), h3_to_parent_macro(p.target_res11, 9))::BIGINT AS target_res9,
        GREATEST(1, COALESCE(p.entity_count_in_ring3, 1))::INTEGER AS entity_weight, TRUE::BOOLEAN AS is_nms_pole
    FROM {elected_poles_expr} p WHERE p.target_res11 > 0
    UNION ALL
    SELECT t.entity_id::VARCHAR AS entity_id, t.tuple_slug::VARCHAR AS tuple_slug,
        COALESCE(NULLIF(t.target_res9, 0), h3_to_parent_macro(t.target_res11, 9))::BIGINT AS target_res9,
        1::INTEGER AS entity_weight, TRUE::BOOLEAN AS is_nms_pole
    FROM {targets_0d_expr} t WHERE t.entity_role = 'NMS_POLE' AND NOT EXISTS (SELECT 1 FROM {elected_poles_expr})
),
all_r9_entities AS (
    SELECT COALESCE(NULLIF(target_res9, 0), h3_to_parent_macro(target_res11, 9))::BIGINT AS target_res9, tuple_slug::VARCHAR AS tuple_slug, entity_id::VARCHAR AS entity_id, 1::INTEGER AS entity_weight, FALSE::BOOLEAN AS is_nms_pole
    FROM {targets_0d_expr} WHERE entity_role != 'NMS_POLE'
    UNION ALL
    SELECT COALESCE(NULLIF(target_res9, 0), h3_to_parent_macro(target_res11, 9))::BIGINT, tuple_slug::VARCHAR, entity_id::VARCHAR, 1::INTEGER, FALSE::BOOLEAN
    FROM {targets_1d_expr}
    UNION ALL
    SELECT COALESCE(NULLIF(target_res9, 0), h3_to_parent_macro(anchor_res11, 9))::BIGINT, tuple_slug::VARCHAR, entity_id::VARCHAR, 1::INTEGER, FALSE::BOOLEAN
    FROM {targets_2d_s1_expr}
    UNION ALL
    SELECT COALESCE(NULLIF(target_res9, 0), h3_to_parent_macro(anchor_res11, 9))::BIGINT, tuple_slug::VARCHAR, entity_id::VARCHAR, 1::INTEGER, FALSE::BOOLEAN
    FROM {targets_2d_sn_expr}
    UNION ALL
    SELECT COALESCE(NULLIF(f.h3_res9, 0), h3_to_parent_macro(f.h3_res12, 9))::BIGINT, f.tuple_slug::VARCHAR, f.entity_id::VARCHAR, 1::INTEGER, FALSE::BOOLEAN
    FROM {magnet_features_expr} f WHERE f.h3_res12 > 0 AND NOT EXISTS (SELECT 1 FROM {targets_0d_expr})
    UNION ALL
    SELECT target_res9, tuple_slug, entity_id, entity_weight, is_nms_pole FROM nms_poles
    UNION ALL
    SELECT COALESCE(NULLIF(f.h3_res9, 0), h3_to_parent_macro(f.h3_res12, 9))::BIGINT, f.tuple_slug::VARCHAR, f.entity_id::VARCHAR, 1::INTEGER, FALSE::BOOLEAN
    FROM {magnet_features_expr} f JOIN tmp_cfg_routing_tuples_52 rt ON f.tuple_slug = TRIM(rt.tuple_slug)
    WHERE f.h3_res12 > 0 AND TRIM(rt.routing_stratum) IN ('STRATUM_1_PROXIMITY_R11', 'STRATUM_2_QUARTER_R10', 'STRATUM_3_CATCHMENT_R9')
),
dedup_r9 AS (
    SELECT target_res9, tuple_slug, entity_id, MAX(entity_weight)::INTEGER AS entity_weight, BOOL_OR(is_nms_pole) AS is_nms_pole,
        DENSE_RANK() OVER (ORDER BY entity_id ASC)::INTEGER AS entity_idx
    FROM all_r9_entities WHERE target_res9 IS NOT NULL AND target_res9 > 0 AND entity_id IS NOT NULL GROUP BY 1, 2, 3
),
indiv_links AS (
    SELECT de.target_res9, st.slug_idx::SMALLINT AS slug_idx, de.entity_idx, de.entity_weight
    FROM dedup_r9 de JOIN tmp_wide12_selected_tuples st ON de.tuple_slug = st.tuple_slug AND st.feature_kind = 'INDIVIDUAL_TUPLE' AND st.emit_individual_iso_cols
),
macro_links AS (
    SELECT de.target_res9, st_m.slug_idx::SMALLINT AS slug_idx, de.entity_idx, 1::INTEGER AS entity_weight
    FROM dedup_r9 de LEFT JOIN tmp_cfg_wide_isochrone_tuples_52 cfg ON de.tuple_slug = TRIM(cfg.tuple_slug)
    JOIN tmp_wide12_selected_tuples st_m ON st_m.feature_kind = 'MACRO_GROUP' AND st_m.emit_individual_iso_cols AND NOT de.is_nms_pole
     AND st_m.tuple_slug = COALESCE(NULLIF(TRIM(cfg.macro_feature_group), ''),
            CASE WHEN de.tuple_slug LIKE '%pharmacy%' OR de.tuple_slug LIKE '%hospital%' OR de.tuple_slug LIKE '%medical%' OR de.tuple_slug LIKE '%clinic%' OR de.tuple_slug LIKE '%doctor%' THEN 'macro_cat_healthcare'
                 WHEN starts_with(de.tuple_slug, 'lu_park__') OR starts_with(de.tuple_slug, 'lu_recreation__') OR starts_with(de.tuple_slug, 'poi_park__') THEN 'macro_cat_park'
                 WHEN de.tuple_slug LIKE '%grocery%' OR de.tuple_slug LIKE '%supermarket%' OR de.tuple_slug LIKE '%bakery%' OR contains(de.tuple_slug, 'convenience_store') THEN 'macro_cat_grocery'
                 WHEN de.tuple_slug LIKE '%restaurant%' OR de.tuple_slug LIKE '%cafe%' OR de.tuple_slug LIKE '%eatery%' THEN 'macro_cat_restaurant_all'
                 WHEN de.tuple_slug LIKE '%school%' OR de.tuple_slug LIKE '%education%' OR de.tuple_slug LIKE '%university%' OR de.tuple_slug LIKE '%college%' THEN 'macro_cat_education'
                 WHEN starts_with(de.tuple_slug, 'stop_') THEN 'macro_cat_public_transit' WHEN starts_with(de.tuple_slug, 'highway_') THEN 'macro_cat_highway_access' ELSE 'NONE' END)
),
merged_r9 AS (
    SELECT target_res9, slug_idx, entity_idx, MAX(entity_weight)::INTEGER AS entity_weight
    FROM (SELECT * FROM indiv_links UNION ALL SELECT * FROM macro_links) GROUP BY 1, 2, 3
)
SELECT target_res9, slug_idx, entity_idx, entity_weight,
    COUNT(*) OVER (PARTITION BY slug_idx, entity_idx)::INTEGER AS n_r9
FROM merged_r9;

CREATE OR REPLACE TEMP TABLE tmp_wide12_res9_single_agg AS
SELECT target_res9::BIGINT AS target_res9, slug_idx::SMALLINT AS slug_idx, SUM(entity_weight)::INTEGER AS cnt_weight
FROM tmp_wide12_res9_base WHERE n_r9 = 1 GROUP BY 1, 2 ORDER BY target_res9 ASC, slug_idx ASC;

CREATE OR REPLACE TEMP TABLE tmp_wide12_res9_multi_ent AS
SELECT target_res9::BIGINT AS target_res9, slug_idx::SMALLINT AS slug_idx, entity_idx::INTEGER AS entity_idx, entity_weight::INTEGER AS entity_weight
FROM tmp_wide12_res9_base WHERE n_r9 > 1 ORDER BY target_res9 ASC, slug_idx ASC, entity_idx ASC;

DROP TABLE IF EXISTS tmp_wide12_res9_base;
