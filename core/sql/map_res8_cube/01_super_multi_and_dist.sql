-- core/sql/map_res8_cube/01_super_multi_and_dist.sql
-- VERSION ID: 01
-- [TOOL-STATS-01] & [REG-SUPER-01] Maps build_super_entity_store (multi_dim & match_distance_stats) into tmp_res8_cube.

WITH s18_un AS (
    SELECT
        h3_parent_res8(h3_cell) AS c8, unnest({p18}) AS rc,
        COALESCE(entity_role, '<NULL>') AS d1, COALESCE(primary_cat, '<NULL>') AS d2,
        COALESCE(host_target_type, '<NULL>') AS d3, COALESCE(match_pass, '<NULL>') AS d4,
        COALESCE(NULLIF(TRIM(divisions.locality_fr), ''), NULLIF(TRIM(divisions.locality_nl), ''), '<NULL>') AS d5,
        CAST(ROUND(COALESCE(match_score, 0.0) * 100) AS BIGINT) AS sc
    FROM read_parquet('{s18_pq}')
)
INSERT INTO tmp_res8_cube
SELECT
    c8, rc.r::INTEGER, COALESCE(rc.c, 0)::BIGINT,
    'build_super_entity_store', 'build_super_entity_store', 'multi_dim',
    d1, d2, d3, d4, d5, COUNT(*)::BIGINT,
    SUM(CASE WHEN d3 NOT IN ('NONE', 'NO_BUILDING') THEN 1 ELSE 0 END)::BIGINT,
    SUM(sc), SUM(sc * sc), MIN(sc), MAX(sc), list(sc)
FROM s18_un
GROUP BY 1, 2, 3, 7, 8, 9, 10, 11;

WITH s18_dist AS (
    SELECT
        h3_parent_res8(h3_cell) AS c8, {resolution}::INTEGER AS r, COALESCE(h3_cell, 0)::BIGINT AS c,
        COALESCE(entity_role, '<NULL>') AS d1, COALESCE(match_pass, '<NULL>') AS d2,
        COALESCE(host_target_type, '<NULL>') AS d3,
        CAST(ROUND(GREATEST(COALESCE(match_distance_m, 0.0), 0.0) * 10) AS BIGINT) AS dm
    FROM read_parquet('{s18_pq}')
    WHERE match_distance_m IS NOT NULL AND match_distance_m >= 0.0
)
INSERT INTO tmp_res8_cube
SELECT
    c8, r, c, 'build_super_entity_store', 'build_super_entity_store', 'match_distance_stats',
    d1, d2, d3, '', '', COUNT(*)::BIGINT, COUNT(*)::BIGINT,
    SUM(dm), SUM(dm * dm), MIN(dm), MAX(dm), list(dm)
FROM s18_dist
GROUP BY 1, 2, 3, 7, 8, 9;