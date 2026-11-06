-- core/sql/wide_feature_table_res12/03_profile_iso_counts.sql
-- VERSION ID: 01
-- [REG-WIDE-01] Computes anti-double-counted reachable entity counts per (origin_idx, slug_idx).

WITH s_agg AS (
    SELECT u.o_idx, sc.slug_idx, SUM(sc.ent_cnt)::INTEGER AS cnt
    FROM {iso_expr} p
    JOIN {orig_view} u ON p.origin_h3_cell = u.origin_h3_cell
    JOIN tmp_wide12_single_cell9_counts sc ON p.isochrone_h3_cell = sc.h3_index
    GROUP BY 1, 2
),
m_agg AS (
    SELECT u.o_idx, mc.slug_idx, COUNT(DISTINCT mc.entity_id)::INTEGER AS cnt
    FROM {iso_expr} p
    JOIN {orig_view} u ON p.origin_h3_cell = u.origin_h3_cell
    JOIN tmp_wide12_multi_cell9_entities mc ON p.isochrone_h3_cell = mc.h3_index
    GROUP BY 1, 2
)
SELECT
    COALESCE(s.o_idx, m.o_idx)::INTEGER AS o_idx,
    COALESCE(s.slug_idx, m.slug_idx)::INTEGER AS slug_idx,
    (COALESCE(s.cnt, 0) + COALESCE(m.cnt, 0))::INTEGER AS cnt
FROM s_agg s
FULL OUTER JOIN m_agg m ON s.o_idx = m.o_idx AND s.slug_idx = m.slug_idx;
