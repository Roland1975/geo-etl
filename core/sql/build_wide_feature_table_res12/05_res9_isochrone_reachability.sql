-- core/sql/build_wide_feature_table_res12/05_res9_isochrone_reachability.sql
-- [REG-WIDE-01], [REG-VAL-12] & [GLOBAL-ARC-45] Multi-resolution pyramid isochrone continuous bracket interpolation and core reachability aggregation.

CREATE OR REPLACE TEMP TABLE tmp_wide12_tier_edges AS
WITH raw_iso AS (
    SELECT o.o_idx::INTEGER AS o_idx, o.origin_h3::BIGINT AS origin_h3,
        {iso_target_col}::BIGINT AS target_h3, i.min_contour_min::SMALLINT AS min_c
    FROM {iso_res9_expr} i
    JOIN tmp_wide12_iso_origins o ON i.origin_h3 = o.origin_h3 AND o.o_idx BETWEEN {o_idx_lo} AND {o_idx_hi}
    WHERE i.mode = '{m_name}' AND i.origin_res = {origin_res} {iso_target_res_filter}
      AND i.origin_h3 BETWEEN {o_lo} AND {o_hi} AND i.min_contour_min <= {max_c_min}
    UNION ALL
    SELECT u.o_idx::INTEGER AS o_idx, 0::BIGINT AS origin_h3,
        u.target_h3::BIGINT AS target_h3, 0::SMALLINT AS min_c
    FROM tmp_wide12_iso_uncovered_origins u
    WHERE u.o_idx BETWEEN {o_idx_lo} AND {o_idx_hi}
),
geo_iso AS (
    SELECT r.o_idx, r.origin_h3, r.target_h3, r.min_c,
        ({prev_c_case_sql})::SMALLINT AS prev_c,
        COALESCE(tc.cx - oc.cx, 0.0)::DOUBLE AS dx,
        COALESCE(tc.cy - oc.cy, 0.0)::DOUBLE AS dy,
        SQRT(POW(COALESCE(tc.cx - oc.cx, 0.0), 2) + POW(COALESCE(tc.cy - oc.cy, 0.0), 2))::DOUBLE AS r_m,
        (CAST(FLOOR((ATAN2(COALESCE(tc.cy - oc.cy, 0.0), COALESCE(tc.cx - oc.cx, 0.0)) + PI()) / (PI() / 3.0)) AS INTEGER) % 6)::SMALLINT AS sector
    FROM raw_iso r
    LEFT JOIN tmp_wide12_cell_coords oc ON r.origin_h3 = oc.h3_cell
    LEFT JOIN tmp_wide12_cell_coords tc ON r.target_h3 = tc.h3_cell
),
sector_radii AS (
    SELECT o_idx, sector, min_c, MAX(r_m)::DOUBLE AS raw_r_max
    FROM geo_iso WHERE min_c > 0 GROUP BY 1, 2, 3
),
sector_cum AS (
    SELECT o_idx, sector, min_c,
        MAX(raw_r_max) OVER (PARTITION BY o_idx, sector ORDER BY min_c ASC ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)::DOUBLE AS r_curr
    FROM sector_radii
),
sector_brackets AS (
    SELECT o_idx, sector, min_c, r_curr,
        COALESCE(LAG(r_curr) OVER (PARTITION BY o_idx, sector ORDER BY min_c ASC), 0.0)::DOUBLE AS r_prev
    FROM sector_cum
)
SELECT g.o_idx, g.origin_h3, g.target_h3, g.min_c,
    CASE
        WHEN g.min_c <= 0 OR (g.r_m < {r_res_m} AND g.prev_c = 0) THEN -1000000.0
        ELSE (
            g.prev_c * 60.0
            + LEAST(1.0, GREATEST(
                CASE WHEN g.prev_c = 0 THEN 0.0 ELSE 0.01 END,
                (g.r_m - COALESCE(sb.r_prev, 0.0)) / GREATEST(1.0, COALESCE(sb.r_curr, g.r_m) - COALESCE(sb.r_prev, 0.0))
            )) * (g.min_c - g.prev_c) * 60.0
        )
    END::DOUBLE AS t_hat_s,
    CASE WHEN g.min_c <= 0 OR g.r_m < {r_res_m} THEN 0.0 ELSE g.dx / g.r_m END::DOUBLE AS ux,
    CASE WHEN g.min_c <= 0 OR g.r_m < {r_res_m} THEN 0.0 ELSE g.dy / g.r_m END::DOUBLE AS uy
FROM geo_iso g
LEFT JOIN sector_brackets sb ON g.o_idx = sb.o_idx AND g.sector = sb.sector AND g.min_c = sb.min_c;

WITH single_part AS (
    SELECT e.o_idx, s.slug_idx::INTEGER AS slug_idx, {single_cnt_proj}
    FROM tmp_wide12_tier_edges e
    JOIN tmp_wide12_tgt_single_agg s ON s.target_res = {target_res} AND e.target_h3 = s.target_h3
    GROUP BY 1, 2
),
multi_min AS (
    SELECT e.o_idx, m.slug_idx::INTEGER AS slug_idx, m.entity_idx,
        MAX(m.entity_weight)::INTEGER AS entity_weight,
        MIN(e.min_c)::SMALLINT AS min_c,
        MIN(e.t_hat_s)::DOUBLE AS min_t_hat_s
    FROM tmp_wide12_tier_edges e
    JOIN tmp_wide12_tgt_multi_ent m ON m.target_res = {target_res} AND e.target_h3 = m.target_h3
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
