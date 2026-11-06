-- core/sql/build_wide_feature_table_res12/02_reachable_counts.sql
-- VERSION ID: 01
-- [REG-WIDE-01] Maps entities to H3 Res 12 target magnets and computes deduplicated reachable counts via res12_tt_edges.

CREATE OR REPLACE TEMP TABLE tmp_wide12_entity_res12_targets AS
WITH unnested_feat AS (
    SELECT f.entity_id, st.slug_idx, unnest(f.magnet_ids) AS magnet_id
    FROM {magnet_features_expr} f JOIN tmp_wide12_selected_tuples st ON f.tuple_slug = st.tuple_slug
    WHERE f.magnet_ids IS NOT NULL AND len(f.magnet_ids) > 0
)
SELECT DISTINCT m.h3_res12 AS target_res12, uf.slug_idx, uf.entity_id
FROM unnested_feat uf JOIN {magnet_index_expr} m ON uf.magnet_id = m.magnet_id WHERE m.h3_res12 > 0
UNION
SELECT DISTINCT f.h3_res12 AS target_res12, st.slug_idx, f.entity_id
FROM {magnet_features_expr} f JOIN tmp_wide12_selected_tuples st ON f.tuple_slug = st.tuple_slug WHERE f.h3_res12 > 0
UNION
SELECT DISTINCT m.h3_res12 AS target_res12, st.slug_idx, m.segment_id AS entity_id
FROM {magnet_index_expr} m JOIN tmp_wide12_selected_tuples st
  ON LOWER(REGEXP_REPLACE('road_' || m.road_class || '__' || m.road_subclass, '[^a-zA-Z0-9_]+', '_', 'g')) = st.tuple_slug
WHERE m.h3_res12 > 0;
