-- core/sql/reduce_res8/01_datamart_sparse_views.sql
-- VERSION ID: 01
-- [TOOL-STATS-01] & [GLOBAL-ARC-44] Creates virtual domain and sparse stats views per report_id.

CREATE OR REPLACE TEMP VIEW v_dm_sparse_stats AS
WITH cell_grouped AS (
    SELECT
        report_id, stage_id, h3_res::INTEGER AS h3_res, dim_1, dim_2, dim_3, dim_4, dim_5,
        h3_cell::BIGINT AS h3_cell, SUM(n_obs)::BIGINT AS cell_obs, SUM(n_active)::BIGINT AS cell_active
    FROM v_cube
    WHERE COALESCE(section_id, 'multi_dim') = 'multi_dim' {report_filter}
    GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9
)
SELECT
    report_id, stage_id, h3_res, dim_1, dim_2, dim_3, dim_4, dim_5,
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
GROUP BY 1, 2, 3, 4, 5, 6, 7, 8;

CREATE OR REPLACE TEMP VIEW v_dm_dom_1 AS SELECT DISTINCT report_id, stage_id, h3_res, dim_1 FROM v_dm_sparse_stats;
CREATE OR REPLACE TEMP VIEW v_dm_dom_2 AS SELECT DISTINCT report_id, stage_id, h3_res, dim_2 FROM v_dm_sparse_stats;
CREATE OR REPLACE TEMP VIEW v_dm_dom_3 AS SELECT DISTINCT report_id, stage_id, h3_res, dim_3 FROM v_dm_sparse_stats;
CREATE OR REPLACE TEMP VIEW v_dm_dom_4 AS SELECT DISTINCT report_id, stage_id, h3_res, dim_4 FROM v_dm_sparse_stats;
CREATE OR REPLACE TEMP VIEW v_dm_dom_5 AS SELECT DISTINCT report_id, stage_id, h3_res, dim_5 FROM v_dm_sparse_stats;
CREATE OR REPLACE TEMP VIEW v_dm_thematic_1_2 AS SELECT DISTINCT report_id, stage_id, h3_res, dim_1, dim_2 FROM v_dm_sparse_stats WHERE stage_id IN ('ingest_overture_transit', 'build_entity_store', 'build_entity_clipped_store', 'filter_entity_store');
CREATE OR REPLACE TEMP VIEW v_dm_fs_1_4 AS SELECT DISTINCT report_id, stage_id, h3_res, dim_1, dim_2, dim_3, dim_4 FROM v_dm_sparse_stats WHERE report_id = 'build_feature_store';
CREATE OR REPLACE TEMP VIEW v_dm_super_1_3 AS SELECT DISTINCT report_id, stage_id, h3_res, dim_1, dim_2, dim_3 FROM v_dm_sparse_stats WHERE report_id = 'build_super_entity_store';
CREATE OR REPLACE TEMP VIEW v_dm_super_role_pass AS SELECT DISTINCT report_id, stage_id, h3_res, dim_1, dim_4 FROM v_dm_sparse_stats WHERE report_id = 'build_super_entity_store';
CREATE OR REPLACE TEMP VIEW v_dm_origins_2_3 AS SELECT DISTINCT report_id, stage_id, h3_res, dim_2, dim_3 FROM v_dm_sparse_stats WHERE report_id = 'build_isochrone_origins';