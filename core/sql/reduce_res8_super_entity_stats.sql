-- core/sql/reduce_res8_super_entity_stats.sql
-- VERSION ID: 01
-- [TOOL-STATS-01] & [REG-SUPER-01] Computes Score (Min, Avg, Std, Med, Max) and Distance (Min, Avg, Med, Max) distribution per (entity_role, match_pass).
WITH sc_agg AS (
    SELECT
        dim_1 AS role,
        dim_4 AS m_pass,
        SUM(n_obs)::BIGINT AS cnt,
        flatten(list(val_list)) AS s_vals
    FROM v_cube
    WHERE report_id = 'build_super_entity_store'
      AND COALESCE(section_id, 'multi_dim') = 'multi_dim'
      AND h3_res = {resolution}
    GROUP BY 1, 2
),
dm_agg AS (
    SELECT
        dim_1 AS role,
        dim_2 AS m_pass,
        flatten(list(val_list)) AS d_vals
    FROM v_cube
    WHERE report_id = 'build_super_entity_store'
      AND section_id = 'match_distance_stats'
      AND h3_res = {resolution}
    GROUP BY 1, 2
)
SELECT
    s.role,
    s.m_pass,
    s.cnt,
    ROUND(COALESCE(list_aggr(s.s_vals, 'min'), 0) / 100.0, 2),
    ROUND(COALESCE(list_aggr(s.s_vals, 'avg'), 0) / 100.0, 2),
    ROUND(COALESCE(list_aggr(s.s_vals, 'stddev_pop'), 0) / 100.0, 2),
    ROUND(COALESCE(list_aggr(s.s_vals, 'median'), 0) / 100.0, 2),
    ROUND(COALESCE(list_aggr(s.s_vals, 'max'), 0) / 100.0, 2),
    ROUND(COALESCE(list_aggr(d.d_vals, 'min'), 0) / 10.0, 1),
    ROUND(COALESCE(list_aggr(d.d_vals, 'avg'), 0) / 10.0, 1),
    ROUND(COALESCE(list_aggr(d.d_vals, 'median'), 0) / 10.0, 1),
    ROUND(COALESCE(list_aggr(d.d_vals, 'max'), 0) / 10.0, 1)
FROM sc_agg s
LEFT JOIN dm_agg d ON s.role = d.role AND s.m_pass = d.m_pass
ORDER BY s.role ASC, s.m_pass ASC