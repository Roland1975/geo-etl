-- core/sql/build_wide_feature_table_res12/02_reachable_counts.sql
-- VERSION ID: 02
-- [REG-WIDE-01] & [GLOBAL-ARC-45] 1NF scalar entity-to-Res12 target mapping with integer entity_idx encoding.

CREATE OR REPLACE TEMP TABLE tmp_wide12_entity_res12_targets AS
WITH raw_targets AS (
    SELECT DISTINCT f.h3_res12::BIGINT AS target_res12, st.slug_idx::SMALLINT AS slug_idx, f.entity_id::VARCHAR AS entity_id
    FROM {magnet_features_expr} f
    JOIN tmp_wide12_selected_tuples st ON f.tuple_slug = st.tuple_slug
    WHERE f.h3_res12 IS NOT NULL AND f.h3_res12 > 0
    UNION
    SELECT DISTINCT m.h3_res12::BIGINT AS target_res12, st.slug_idx::SMALLINT AS slug_idx, m.segment_id::VARCHAR AS entity_id
    FROM {magnet_index_expr} m
    JOIN tmp_wide12_selected_tuples st
      ON LOWER(REGEXP_REPLACE('road_' || m.road_class || '__' || m.road_subclass, '[^a-zA-Z0-9_]+', '_', 'g')) = st.tuple_slug
    WHERE m.h3_res12 IS NOT NULL AND m.h3_res12 > 0
)
SELECT
    target_res12,
    slug_idx,
    DENSE_RANK() OVER (ORDER BY entity_id ASC)::INTEGER AS entity_idx
FROM raw_targets
ORDER BY target_res12 ASC, slug_idx ASC;
