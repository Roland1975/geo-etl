-- core/sql/map_res8_cube_super_entity.sql
-- VERSION ID: 04
-- [TOOL-STATS-01], [REG-SUPER-01] & [GLOBAL-ARC-25] Maps build_super_entity_store (multi_dim, match_distance_stats, topo_reconciliation, empty_shell_anomalies) into tmp_res8_cube.

WITH s18_un AS (
    SELECT
        h3_parent_res8(h3_cell) AS c8,
        unnest({p18}) AS rc,
        COALESCE(entity_role, '<NULL>') AS d1,
        COALESCE(primary_cat, '<NULL>') AS d2,
        COALESCE(host_target_type, '<NULL>') AS d3,
        COALESCE(match_pass, '<NULL>') AS d4,
        COALESCE(NULLIF(TRIM(divisions.locality_fr), ''), NULLIF(TRIM(divisions.locality_nl), ''), '<NULL>') AS d5,
        CAST(ROUND(COALESCE(match_score, 0.0) * 100) AS BIGINT) AS sc
    FROM read_parquet('{s18_pq}')
)
INSERT INTO tmp_res8_cube
SELECT
    c8, rc.r::INTEGER, COALESCE(rc.c, 0)::BIGINT,
    'build_super_entity_store', 'build_super_entity_store', 'multi_dim',
    d1, d2, d3, d4, d5,
    COUNT(*)::BIGINT,
    SUM(CASE WHEN d3 NOT IN ('NONE', 'NO_BUILDING') THEN 1 ELSE 0 END)::BIGINT,
    SUM(sc), SUM(sc * sc), MIN(sc), MAX(sc), list(sc)
FROM s18_un
GROUP BY 1, 2, 3, 7, 8, 9, 10, 11;

WITH s18_dist AS (
    SELECT
        h3_parent_res8(h3_cell) AS c8,
        {resolution}::INTEGER AS r,
        COALESCE(h3_cell, 0)::BIGINT AS c,
        COALESCE(entity_role, '<NULL>') AS d1,
        COALESCE(match_pass, '<NULL>') AS d2,
        COALESCE(host_target_type, '<NULL>') AS d3,
        CAST(ROUND(GREATEST(COALESCE(match_distance_m, 0.0), 0.0) * 10) AS BIGINT) AS dm
    FROM read_parquet('{s18_pq}')
    WHERE match_distance_m IS NOT NULL AND match_distance_m >= 0.0
)
INSERT INTO tmp_res8_cube
SELECT
    c8, r, c,
    'build_super_entity_store', 'build_super_entity_store', 'match_distance_stats',
    d1, d2, d3, '', '',
    COUNT(*)::BIGINT, COUNT(*)::BIGINT,
    SUM(dm), SUM(dm * dm), MIN(dm), MAX(dm), list(dm)
FROM s18_dist
GROUP BY 1, 2, 3, 7, 8, 9;

WITH s18_topo AS (
    SELECT
        h3_parent_res8(h3_cell) AS c8,
        {resolution}::INTEGER AS r,
        COALESCE(h3_cell, 0)::BIGINT AS c,
        COALESCE(primary_cat, 'unclassified') AS d1,
        COALESCE(topo_match_status, 'ISOLATED_UNMATCHED') AS d2,
        CASE WHEN best_pass IS NOT NULL THEN 'PASS_' || CAST(best_pass AS VARCHAR)
             WHEN best_segment_id IS NOT NULL THEN 'ADDR_FALLBACK'
             ELSE 'NONE' END AS d3
    FROM read_parquet('{s18_pq}')
    WHERE entity_role = 'BUILDING'
)
INSERT INTO tmp_res8_cube
SELECT
    c8, r, c,
    'build_super_entity_store', 'build_super_entity_store', 'topo_reconciliation',
    d1, d2, d3, '', '',
    COUNT(*)::BIGINT,
    SUM(CASE WHEN d2 != 'ISOLATED_UNMATCHED' THEN 1 ELSE 0 END)::BIGINT,
    COUNT(*)::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[]
FROM s18_topo
GROUP BY 1, 2, 3, 7, 8, 9;

WITH s18_anom AS (
    SELECT
        h3_parent_res8(h3_cell) AS c8,
        {resolution}::INTEGER AS r,
        COALESCE(h3_cell, 0)::BIGINT AS c,
        unnest([
            CASE WHEN h3_res9 IS NULL OR len(h3_res9) = 0 OR h3_cell IS NULL OR h3_cell <= 0 THEN 'EMPTY_H3_ARRAY' END,
            CASE WHEN entity_role = 'ADDRESS' AND (NULLIF(TRIM(COALESCE(street_fr, street_nl, '')), '') IS NULL OR NULLIF(TRIM(COALESCE(house_number, '')), '') IS NULL) THEN 'ADDRESS_MISSING_STREET_OR_NUMBER' END,
            CASE WHEN entity_role = 'BUILDING' AND primary_cat IN ('residential', 'commercial', 'education', 'medical', 'civic') AND COALESCE(topo_match_status, 'ISOLATED_UNMATCHED') = 'ISOLATED_UNMATCHED' THEN 'HABITED_BUILDING_ISOLATED_ROAD' END,
            CASE WHEN NULLIF(TRIM(COALESCE(divisions.locality_fr, divisions.locality_nl, '')), '') IS NULL THEN 'MISSING_DIVISION_LOCALITY' END,
            CASE WHEN match_pass IN ('PASS_2_META_10M', 'PASS_3_PROX_3M') AND match_score < {anomaly_low_score_threshold} THEN 'LOW_LEXICAL_SCORE_MATCH' END
        ]) AS anom
    FROM read_parquet('{s18_pq}')
)
INSERT INTO tmp_res8_cube
SELECT
    c8, r, c,
    'build_super_entity_store', 'build_super_entity_store', 'empty_shell_anomalies',
    anom, '', '', '', '',
    COUNT(*)::BIGINT, COUNT(*)::BIGINT, COUNT(*)::BIGINT,
    0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[]
FROM s18_anom
WHERE anom IS NOT NULL
GROUP BY 1, 2, 3, 7;