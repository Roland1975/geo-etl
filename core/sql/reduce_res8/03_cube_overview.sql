-- core/sql/reduce_res8/03_cube_overview.sql
-- VERSION ID: 02
-- [TOOL-STATS-01] & [GLOBAL-DEF-TOI] Summarizes active TOI macro_cell_res8 counts across all analytical and thematic stages.

SELECT
    CASE WHEN macro_cell_res8 = 0 THEN '0 (Out-of-TOI)' ELSE printf('%x', macro_cell_res8) END,
    COUNT(DISTINCT report_id),
    SUM(n_obs) FILTER (WHERE stage_id = 'build_entity_store' AND h3_res = 8),
    SUM(n_obs) FILTER (WHERE stage_id = 'build_entity_clipped_store' AND h3_res = {resolution}),
    SUM(n_obs) FILTER (WHERE stage_id = 'filter_entity_store' AND h3_res = {resolution}),
    SUM(n_obs) FILTER (WHERE stage_id = 'build_division_store' AND h3_res = {resolution}),
    SUM(n_obs) FILTER (WHERE stage_id = 'build_super_entity_store' AND COALESCE(section_id, 'multi_dim') = 'multi_dim' AND h3_res = {resolution}),
    SUM(n_obs) FILTER (WHERE stage_id = 'build_feature_store' AND h3_res = {resolution}),
    SUM(n_obs) FILTER (WHERE stage_id = 'build_context_store_res10' AND h3_res = 10),
    SUM(n_obs) FILTER (WHERE stage_id = 'build_wide_feature_table_res11' AND h3_res = 11)
FROM v_cube
WHERE macro_cell_res8 > 0
GROUP BY macro_cell_res8
HAVING COALESCE(SUM(n_obs) FILTER (WHERE stage_id = 'build_entity_store' AND h3_res = 8), 0) > 0
    OR COALESCE(SUM(n_obs) FILTER (WHERE stage_id = 'build_entity_clipped_store' AND h3_res = {resolution}), 0) > 0
    OR COALESCE(SUM(n_obs) FILTER (WHERE stage_id = 'filter_entity_store' AND h3_res = {resolution}), 0) > 0
    OR COALESCE(SUM(n_obs) FILTER (WHERE stage_id = 'build_division_store' AND h3_res = {resolution}), 0) > 0
    OR COALESCE(SUM(n_obs) FILTER (WHERE stage_id = 'build_super_entity_store' AND COALESCE(section_id, 'multi_dim') = 'multi_dim' AND h3_res = {resolution}), 0) > 0
    OR COALESCE(SUM(n_obs) FILTER (WHERE stage_id = 'build_feature_store' AND h3_res = {resolution}), 0) > 0
    OR COALESCE(SUM(n_obs) FILTER (WHERE stage_id = 'build_context_store_res10' AND h3_res = 10), 0) > 0
    OR COALESCE(SUM(n_obs) FILTER (WHERE stage_id = 'build_wide_feature_table_res11' AND h3_res = 11), 0) > 0
ORDER BY macro_cell_res8 ASC;