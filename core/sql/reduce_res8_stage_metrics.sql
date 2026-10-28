-- core/sql/reduce_res8_stage_metrics.sql
-- VERSION ID: 01
-- [TOOL-STATS-01] Late Cartesian Hydration SQL for assemble_metrics in reduce_res8_reports.
WITH dom_profile AS (
    SELECT DISTINCT dim_1 AS costing, CAST(dim_2 AS INTEGER) AS contour
    FROM v_cube
    WHERE report_id = 'assemble_metrics' AND stage_id = 'assemble_metrics' AND h3_res = {resolution}
),
dom_metric AS (
    SELECT DISTINCT dim_3 AS metric_domain, dim_4 AS metric_category
    FROM v_cube
    WHERE report_id = 'assemble_metrics' AND stage_id = 'assemble_metrics' AND h3_res = {resolution}
),
grid AS (
    SELECT p.costing, p.contour, m.metric_domain, m.metric_category
    FROM dom_profile p
    CROSS JOIN dom_metric m
),
agg AS (
    SELECT
        dim_1 AS costing,
        CAST(dim_2 AS INTEGER) AS contour,
        dim_3 AS metric_domain,
        dim_4 AS metric_category,
        SUM(n_obs)::BIGINT AS total_origins,
        SUM(n_active)::BIGINT AS active_origins,
        flatten(list(val_list)) AS vals
    FROM v_cube
    WHERE report_id = 'assemble_metrics' AND stage_id = 'assemble_metrics' AND h3_res = {resolution}
    GROUP BY 1, 2, 3, 4
)
SELECT
    g.costing,
    g.contour,
    g.metric_domain,
    g.metric_category,
    COALESCE(a.total_origins, 0::BIGINT),
    COALESCE(a.active_origins, 0::BIGINT),
    COALESCE(list_aggr(a.vals, 'min'), 0)::BIGINT,
    ROUND(COALESCE(list_aggr(a.vals, 'avg'), 0.0), 1),
    ROUND(COALESCE(list_aggr(a.vals, 'median'), 0.0), 1),
    COALESCE(list_aggr(a.vals, 'max'), 0)::BIGINT
FROM grid g
LEFT JOIN agg a
  ON g.costing = a.costing AND g.contour = a.contour
 AND g.metric_domain = a.metric_domain AND g.metric_category = a.metric_category
ORDER BY g.costing ASC, g.contour ASC, g.metric_domain ASC, g.metric_category ASC