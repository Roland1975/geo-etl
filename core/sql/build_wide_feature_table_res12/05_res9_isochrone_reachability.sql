-- core/sql/build_wide_feature_table_res12/05_res9_isochrone_reachability.sql
-- VERSION ID: 01
-- [REG-WIDE-01], [REG-VAL-12] & [GLOBAL-ARC-45] Origin-grain Res 9 isochrone aggregation with DISTINCT_ENTITY_ID anti-double-counting.

WITH iso_edges AS (
    SELECT o.o_idx::INTEGER AS o_idx, i.target_res9::BIGINT AS target_res9, i.min_contour_min::SMALLINT AS min_c
    FROM {iso_res9_expr} i
    JOIN tmp_wide12_iso_origins o ON i.origin_h3 = o.origin_h3
    WHERE i.mode = '{m_name}' AND i.origin_res = {origin_res} AND i.min_contour_min <= {max_c_min}
    UNION ALL
    SELECT u.o_idx::INTEGER AS o_idx, u.target_res9::BIGINT AS target_res9, 0::SMALLINT AS min_c
    FROM tmp_wide12_iso_uncovered_origins u
),
single_part AS (
    SELECT e.o_idx, s.slug_idx::INTEGER AS slug_idx, {single_cnt_proj}
    FROM iso_edges e
    JOIN tmp_wide12_res9_single_agg s ON e.target_res9 = s.target_res9
    GROUP BY 1, 2
),
multi_min AS (
    SELECT e.o_idx, m.slug_idx::INTEGER AS slug_idx, m.entity_idx,
        MAX(m.entity_weight)::INTEGER AS entity_weight, MIN(e.min_c)::SMALLINT AS min_c
    FROM iso_edges e
    JOIN tmp_wide12_res9_multi_ent m ON e.target_res9 = m.target_res9
    GROUP BY 1, 2, 3
),
multi_part AS (
    SELECT o_idx, slug_idx, {multi_cnt_proj}
    FROM multi_min
    GROUP BY 1, 2
),
combined AS (
    SELECT * FROM single_part
    UNION ALL
    SELECT * FROM multi_part
)
SELECT o_idx, slug_idx, {sum_cnt_proj}
FROM combined
GROUP BY 1, 2;
