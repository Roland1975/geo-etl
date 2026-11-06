-- core/sql/wide_feature_table_res12/02_local_and_res9_entity_spans.sql
-- VERSION ID: 01
-- [REG-WIDE-01] Pre-computes single-cell vs multi-cell H3 Res 9 entity spans for anti-double-counting.

CREATE OR REPLACE TEMP TABLE tmp_wide12_entity_res9_raw AS
WITH unnested_feat AS (
    SELECT f.entity_id, st.slug_idx, unnest(f.magnet_ids) AS magnet_id
    FROM {magnet_features_expr} f JOIN tmp_wide12_selected_tuples st ON f.tuple_slug = st.tuple_slug
    WHERE f.magnet_ids IS NOT NULL AND len(f.magnet_ids) > 0
)
SELECT DISTINCT m.h3_res9 AS h3_index, uf.slug_idx, uf.entity_id
FROM unnested_feat uf JOIN {magnet_index_expr} m ON uf.magnet_id = m.magnet_id WHERE m.h3_res9 > 0
UNION
SELECT DISTINCT f.h3_res9 AS h3_index, st.slug_idx, f.entity_id
FROM {magnet_features_expr} f JOIN tmp_wide12_selected_tuples st ON f.tuple_slug = st.tuple_slug WHERE f.h3_res9 > 0
UNION
SELECT DISTINCT m.h3_res9 AS h3_index, st.slug_idx, m.segment_id AS entity_id
FROM {magnet_index_expr} m JOIN tmp_wide12_selected_tuples st
  ON LOWER(REGEXP_REPLACE('road_' || m.road_class || '__' || m.road_subclass, '[^a-zA-Z0-9_]+', '_', 'g')) = st.tuple_slug
WHERE m.h3_res9 > 0;

CREATE OR REPLACE TEMP TABLE tmp_wide12_single_cell9_counts AS
WITH ent_span AS (
    SELECT slug_idx, entity_id, COUNT(*)::INTEGER AS n_c9, FIRST(h3_index) AS single_h3_index
    FROM tmp_wide12_entity_res9_raw GROUP BY 1, 2
)
SELECT single_h3_index AS h3_index, slug_idx, COUNT(*)::INTEGER AS ent_cnt
FROM ent_span WHERE n_c9 = 1 GROUP BY 1, 2;

CREATE OR REPLACE TEMP TABLE tmp_wide12_multi_cell9_entities AS
WITH multi_ids AS (
    SELECT slug_idx, entity_id FROM tmp_wide12_entity_res9_raw GROUP BY 1, 2 HAVING COUNT(*) > 1
)
SELECT r.h3_index, r.slug_idx, r.entity_id
FROM tmp_wide12_entity_res9_raw r JOIN multi_ids m ON r.slug_idx = m.slug_idx AND r.entity_id = m.entity_id;
