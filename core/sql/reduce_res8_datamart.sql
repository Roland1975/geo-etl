-- core/sql/reduce_res8_datamart.sql
-- VERSION ID: 04
-- [TOOL-STATS-01], [GLOBAL-ARC-36] & [GLOBAL-ARC-44] Hierarchical Cartesian Locking & cellular distribution SQL.
WITH cell_grouped AS (
    SELECT report_id, stage_id, h3_res::INTEGER AS h3_res, dim_1, dim_2, dim_3, dim_4, dim_5,
           h3_cell::BIGINT AS h3_cell, SUM(n_obs)::BIGINT AS cell_obs, SUM(n_active)::BIGINT AS cell_active
    FROM v_cube
    WHERE COALESCE(section_id, 'multi_dim') = 'multi_dim' {report_filter}
    GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9
),
sparse_stats AS (
    SELECT report_id, stage_id, h3_res, dim_1, dim_2, dim_3, dim_4, dim_5,
           SUM(cell_obs)::BIGINT AS n_obs, SUM(cell_active)::BIGINT AS n_active,
           COUNT(DISTINCT h3_cell) FILTER (WHERE h3_cell > 0)::BIGINT AS n_cells,
           COALESCE(MIN(cell_obs), 0)::BIGINT AS min_val, COALESCE(MAX(cell_obs), 0)::BIGINT AS max_val,
           ROUND(COALESCE(AVG(cell_obs), 0.0), 2)::DOUBLE AS avg_val,
           ROUND(COALESCE(STDDEV_POP(cell_obs), 0.0), 2)::DOUBLE AS std_val,
           ROUND(COALESCE(MEDIAN(cell_obs), 0.0), 2)::DOUBLE AS med_val,
           COALESCE(
               (list({'h3_cell': h3_cell, 'cell_cnt': cell_obs} ORDER BY cell_obs DESC, h3_cell ASC) FILTER (WHERE h3_cell > 0))[1:200],
               []::STRUCT(h3_cell BIGINT, cell_cnt BIGINT)[]
           ) AS h3_cells
    FROM cell_grouped
    GROUP BY 1, 2, 3, 4, 5, 6, 7, 8
),
dom_1 AS (SELECT DISTINCT report_id, stage_id, h3_res, dim_1 FROM sparse_stats),
dom_2 AS (SELECT DISTINCT report_id, stage_id, h3_res, dim_2 FROM sparse_stats),
dom_3 AS (SELECT DISTINCT report_id, stage_id, h3_res, dim_3 FROM sparse_stats),
dom_4 AS (SELECT DISTINCT report_id, stage_id, h3_res, dim_4 FROM sparse_stats),
dom_5 AS (SELECT DISTINCT report_id, stage_id, h3_res, dim_5 FROM sparse_stats),
dom_thematic_1_2 AS (
    SELECT DISTINCT report_id, stage_id, h3_res, dim_1, dim_2 FROM sparse_stats
    WHERE stage_id IN ('ingest_overture_transit', 'build_entity_store', 'build_entity_clipped_store', 'filter_entity_store')
),
dom_fs_1_4 AS (
    SELECT DISTINCT report_id, stage_id, h3_res, dim_1, dim_2, dim_3, dim_4 FROM sparse_stats
    WHERE report_id = 'build_feature_store'
),
dom_super_1_3 AS (
    SELECT DISTINCT report_id, stage_id, h3_res, dim_1, dim_2, dim_3 FROM sparse_stats
    WHERE report_id = 'build_super_entity_store'
),
dom_super_role_pass AS (
    SELECT DISTINCT report_id, stage_id, h3_res, dim_1, dim_4 FROM sparse_stats
    WHERE report_id = 'build_super_entity_store'
),
dom_origins_2_3 AS (
    SELECT DISTINCT report_id, stage_id, h3_res, dim_2, dim_3 FROM sparse_stats
    WHERE report_id = 'build_isochrone_origins'
),
cartesian_grid AS (
    SELECT t12.report_id, t12.stage_id, t12.h3_res, t12.dim_1, t12.dim_2, d3.dim_3, d4.dim_4, d5.dim_5
    FROM dom_thematic_1_2 t12
    JOIN dom_3 d3 USING (report_id, stage_id, h3_res)
    JOIN dom_4 d4 USING (report_id, stage_id, h3_res)
    JOIN dom_5 d5 USING (report_id, stage_id, h3_res)
    UNION ALL
    SELECT fs.report_id, fs.stage_id, fs.h3_res, fs.dim_1, fs.dim_2, fs.dim_3, fs.dim_4, d5.dim_5
    FROM dom_fs_1_4 fs JOIN dom_5 d5 USING (report_id, stage_id, h3_res)
    UNION ALL
    SELECT s13.report_id, s13.stage_id, s13.h3_res, s13.dim_1, s13.dim_2, s13.dim_3, srp.dim_4, d5.dim_5
    FROM dom_super_1_3 s13
    JOIN dom_super_role_pass srp USING (report_id, stage_id, h3_res, dim_1)
    JOIN dom_5 d5 USING (report_id, stage_id, h3_res)
    UNION ALL
    SELECT d1.report_id, d1.stage_id, d1.h3_res, d1.dim_1, o23.dim_2, o23.dim_3, d4.dim_4, d5.dim_5
    FROM dom_1 d1
    JOIN dom_origins_2_3 o23 USING (report_id, stage_id, h3_res)
    JOIN dom_4 d4 USING (report_id, stage_id, h3_res)
    JOIN dom_5 d5 USING (report_id, stage_id, h3_res)
    UNION ALL
    SELECT d1.report_id, d1.stage_id, d1.h3_res, d1.dim_1, d2.dim_2, d3.dim_3, d4.dim_4, d5.dim_5
    FROM dom_1 d1
    JOIN dom_2 d2 USING (report_id, stage_id, h3_res)
    JOIN dom_3 d3 USING (report_id, stage_id, h3_res)
    JOIN dom_4 d4 USING (report_id, stage_id, h3_res)
    JOIN dom_5 d5 USING (report_id, stage_id, h3_res)
    WHERE d1.stage_id NOT IN ('ingest_overture_transit', 'build_entity_store', 'build_entity_clipped_store', 'filter_entity_store')
      AND d1.report_id NOT IN ('build_feature_store', 'build_super_entity_store', 'build_isochrone_origins')
      AND (
          d1.report_id != 'topology_face_to_face'
          OR (d3.dim_3 = 'ISOLATED' AND d4.dim_4 = 'NONE' AND d5.dim_5 = '0')
          OR (d3.dim_3 != 'ISOLATED' AND d4.dim_4 != 'NONE' AND d5.dim_5 != '0')
      )
)
SELECT
    g.report_id::VARCHAR AS report_id, g.stage_id::VARCHAR AS stage_id, g.h3_res::INTEGER AS h3_res,
    (s.n_obs IS NULL OR s.n_obs = 0)::BOOLEAN AS is_cartesian_zero,
    g.dim_1::VARCHAR AS dim_1, g.dim_2::VARCHAR AS dim_2, g.dim_3::VARCHAR AS dim_3,
    g.dim_4::VARCHAR AS dim_4, g.dim_5::VARCHAR AS dim_5,
    COALESCE(s.n_obs, 0)::BIGINT AS n_obs, COALESCE(s.n_active, 0)::BIGINT AS n_active,
    COALESCE(s.n_cells, 0)::BIGINT AS n_cells,
    COALESCE(
        ROUND(COALESCE(s.n_obs, 0) * 100.0 / NULLIF(SUM(COALESCE(s.n_obs, 0)) OVER (PARTITION BY g.report_id, g.stage_id, g.h3_res), 0), 2),
        0.0
    )::DOUBLE AS pct,
    COALESCE(s.min_val, 0)::BIGINT AS min_val, COALESCE(s.max_val, 0)::BIGINT AS max_val,
    COALESCE(s.avg_val, 0.0)::DOUBLE AS avg_val, COALESCE(s.std_val, 0.0)::DOUBLE AS std_val,
    COALESCE(s.med_val, 0.0)::DOUBLE AS med_val,
    COALESCE(s.h3_cells, []::STRUCT(h3_cell BIGINT, cell_cnt BIGINT)[]) AS h3_cells
FROM cartesian_grid g
LEFT JOIN sparse_stats s
  ON g.report_id = s.report_id AND g.stage_id = s.stage_id AND g.h3_res = s.h3_res
 AND g.dim_1 = s.dim_1 AND g.dim_2 = s.dim_2 AND g.dim_3 = s.dim_3 AND g.dim_4 = s.dim_4 AND g.dim_5 = s.dim_5
WHERE g.report_id != 'build_division_store' OR COALESCE(s.n_obs, 0) > 0
ORDER BY g.report_id ASC, g.stage_id ASC, g.h3_res ASC, n_obs DESC, g.dim_1 ASC, g.dim_2 ASC, g.dim_3 ASC, g.dim_4 ASC, g.dim_5 ASC