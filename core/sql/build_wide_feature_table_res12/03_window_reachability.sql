-- core/sql/build_wide_feature_table_res12/03_window_reachability.sql
-- VERSION ID: 03
-- [REG-WIDE-01] & [GLOBAL-ARC-45] Single-pass Z-Order windowed reachability aggregation with DISTINCT_ENTITY_ID and min:dist_m bounds.

WITH win_min AS (
    SELECT
        s.r12_idx::INTEGER AS r12_idx,
        t.slug_idx::SMALLINT AS slug_idx,
        t.entity_idx,
        MAX(t.entity_weight)::INTEGER AS entity_weight,
        MIN(e.travel_time_sec)::SMALLINT AS min_tt,
        MIN(e.network_dist_m)::INTEGER AS min_dist
    FROM {tt_edges_expr} e
    JOIN tmp_wide12_spine s ON e.origin_res12 = s.h3_res12
    JOIN tmp_wide12_entity_res12_targets t ON e.target_res12 = t.target_res12
    WHERE s.r12_idx BETWEEN {start_idx} AND {end_idx}
      AND e.origin_res12 BETWEEN {r12_lo} AND {r12_hi}
      AND e.mode = '{m_name}'
      AND e.travel_time_sec <= {max_sec}
      AND e.network_dist_m <= {max_dist_m}
    GROUP BY 1, 2, 3
)
SELECT
    r12_idx,
    slug_idx::INTEGER AS slug_idx,
    {cnt_proj}
FROM win_min
GROUP BY 1, 2;
