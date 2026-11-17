-- core/sql/build_wide_feature_table_res12/02_reachable_counts.sql
-- VERSION ID: 04
-- [REG-WIDE-01], [REG-WIDE-02], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] 1NF entity-to-Res12 target mapping (individual + macro_feature_group) with DISTINCT_ENTITY_ID encoding.

CREATE OR REPLACE TEMP TABLE tmp_wide12_origins_r11 AS
SELECT
    origin_res11::BIGINT AS origin_res11,
    anchor_res12::BIGINT AS anchor_res12
FROM {origins_res11_expr}
WHERE origin_res11 IS NOT NULL AND origin_res11 > 0;

CREATE OR REPLACE TEMP TABLE tmp_wide12_entity_res12_targets AS
WITH all_raw_entities AS (
    SELECT f.h3_res12::BIGINT AS target_res12, f.tuple_slug::VARCHAR AS tuple_slug, f.entity_id::VARCHAR AS entity_id
    FROM {magnet_features_expr} f
    WHERE f.h3_res12 IS NOT NULL AND f.h3_res12 > 0
    UNION ALL
    SELECT m.h3_res12::BIGINT AS target_res12,
        LOWER(REGEXP_REPLACE('road_' || m.road_class || '__' || m.road_subclass, '[^a-zA-Z0-9_]+', '_', 'g')) AS tuple_slug,
        m.segment_id::VARCHAR AS entity_id
    FROM {magnet_index_expr} m
    WHERE m.h3_res12 IS NOT NULL AND m.h3_res12 > 0
    UNION ALL
    SELECT
        COALESCE(NULLIF(o.anchor_res12, 0), h3_latlng_to_cell_udf(u.lat, u.lon, 12))::BIGINT AS target_res12,
        u.tuple_slug::VARCHAR AS tuple_slug,
        u.entity_id::VARCHAR AS entity_id
    FROM (
        SELECT entity_id, tuple_slug, target_res11 AS anchor_res11, lon, lat FROM {targets_0d_expr}
        UNION ALL
        SELECT entity_id, tuple_slug, target_res11 AS anchor_res11, lon, lat FROM {targets_1d_expr}
        UNION ALL
        SELECT entity_id, tuple_slug, anchor_res11, lon, lat FROM {targets_2d_s1_expr}
        UNION ALL
        SELECT entity_id, tuple_slug, anchor_res11, lon, lat FROM {targets_2d_sn_expr}
    ) u
    LEFT JOIN tmp_wide12_origins_r11 o ON u.anchor_res11 = o.origin_res11
),
dedup_entities AS (
    SELECT DISTINCT
        target_res12,
        tuple_slug,
        entity_id,
        DENSE_RANK() OVER (ORDER BY entity_id ASC)::INTEGER AS entity_idx
    FROM all_raw_entities
    WHERE target_res12 IS NOT NULL AND target_res12 > 0 AND entity_id IS NOT NULL
),
indiv_links AS (
    SELECT
        de.target_res12,
        st.slug_idx::SMALLINT AS slug_idx,
        de.entity_idx
    FROM dedup_entities de
    JOIN tmp_wide12_selected_tuples st
      ON de.tuple_slug = st.tuple_slug AND st.feature_kind = 'INDIVIDUAL_TUPLE'
),
macro_links AS (
    SELECT
        de.target_res12,
        st_m.slug_idx::SMALLINT AS slug_idx,
        de.entity_idx
    FROM dedup_entities de
    LEFT JOIN tmp_cfg_wide_isochrone_tuples_52 cfg ON de.tuple_slug = TRIM(cfg.tuple_slug)
    JOIN tmp_wide12_selected_tuples st_m
      ON st_m.feature_kind = 'MACRO_GROUP'
     AND st_m.tuple_slug = COALESCE(NULLIF(TRIM(cfg.macro_feature_group), ''),
            CASE
                WHEN de.tuple_slug LIKE '%pharmacy%' OR de.tuple_slug LIKE '%hospital%' OR de.tuple_slug LIKE '%medical%' OR de.tuple_slug LIKE '%clinic%' OR de.tuple_slug LIKE '%doctor%' THEN 'macro_cat_healthcare'
                WHEN starts_with(de.tuple_slug, 'lu_park__') OR starts_with(de.tuple_slug, 'lu_recreation__') OR starts_with(de.tuple_slug, 'poi_park__') THEN 'macro_cat_park'
                WHEN de.tuple_slug LIKE '%grocery%' OR de.tuple_slug LIKE '%supermarket%' OR de.tuple_slug LIKE '%bakery%' OR contains(de.tuple_slug, 'convenience_store') THEN 'macro_cat_grocery'
                WHEN de.tuple_slug LIKE '%restaurant%' OR de.tuple_slug LIKE '%cafe%' OR de.tuple_slug LIKE '%eatery%' THEN 'macro_cat_restaurant_all'
                WHEN de.tuple_slug LIKE '%school%' OR de.tuple_slug LIKE '%education%' OR de.tuple_slug LIKE '%university%' OR de.tuple_slug LIKE '%college%' THEN 'macro_cat_education'
                WHEN starts_with(de.tuple_slug, 'stop_') THEN 'macro_cat_public_transit'
                WHEN starts_with(de.tuple_slug, 'highway_') THEN 'macro_cat_highway_access'
                ELSE 'NONE'
            END
        )
)
SELECT DISTINCT target_res12, slug_idx, entity_idx
FROM (SELECT * FROM indiv_links UNION ALL SELECT * FROM macro_links)
ORDER BY target_res12 ASC, slug_idx ASC, entity_idx ASC;
