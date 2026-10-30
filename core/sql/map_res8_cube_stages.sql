-- core/sql/map_res8_cube_stages.sql
-- VERSION ID: 02
-- [TOOL-STATS-01] Maps division_store, context_store_res10, and wide_feature_table_res11 into tmp_res8_cube.

-- SECTION 1: build_division_store
WITH div_raw AS (
    SELECT
        COALESCE(parent_h3_cell, h3_parent_res8(h3_cell))::BIGINT AS c8,
        unnest([STRUCT_PACK(r := 9, c := h3_cell), STRUCT_PACK(r := 8, c := parent_h3_cell)]) AS rc,
        division_id,
        CAST(hierarchy_level AS VARCHAR) AS d1,
        COALESCE(subtype, '<NULL>') AS d2,
        COALESCE(NULLIF(name_fr, ''), NULLIF(name_nl, ''), NULLIF(name, ''), '<NULL>') AS d3
    FROM read_parquet('{div_pq}')
),
div_un AS (
    SELECT
        FIRST(c8) AS c8,
        rc.r::INTEGER AS r,
        COALESCE(rc.c, 0)::BIGINT AS c,
        division_id,
        FIRST(d1) AS d1,
        FIRST(d2) AS d2,
        FIRST(d3) AS d3,
        CASE
            WHEN row_number() OVER (PARTITION BY rc.r, division_id ORDER BY rc.c) = 1 THEN 1
            ELSE 0
        END AS is_new_div
    FROM div_raw
    GROUP BY rc.r, rc.c, division_id
)
INSERT INTO tmp_res8_cube
SELECT
    c8, r, c,
    'build_division_store', 'build_division_store', 'multi_dim',
    d1, d2, d3, '', '',
    COUNT(*)::BIGINT, SUM(is_new_div)::BIGINT, COUNT(*)::BIGINT,
    0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[]
FROM div_un
GROUP BY 1, 2, 3, 7, 8, 9;