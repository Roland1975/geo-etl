-- core/sql/map_res8_cube/03_topology_joined_view.sql
-- VERSION ID: 02
-- [TOOL-STATS-01] & [REG-GEO-02] Creates v_cube_joined_topo view enriching buildings with imputed SuperEntity subtype.

CREATE OR REPLACE TEMP VIEW v_cube_joined_topo AS
WITH super_bld AS (
    {super_bld_cte}
),
bld_entities AS (
    SELECT
        {b_id_col} AS building_id,
        COALESCE(FIRST(h3_res8[1]), 0)::BIGINT AS c8,
        {c9_expr} AS c9,
        NULLIF(TRIM(CAST(FIRST(misc.subtype) AS VARCHAR)), '') AS raw_subtype,
        COALESCE(CAST(FIRST(misc.class) AS VARCHAR), '<NULL>') AS bld_class
    FROM {bld_expr}
    GROUP BY 1
),
topo_norm AS (
    SELECT
        regexp_replace(building_id::VARCHAR, '_[0-9a-f]{{15}}_[0-9]+$', '') AS building_id,
        facing_segments
    FROM read_parquet('{store_pq}')
    WHERE facing_segments IS NOT NULL AND len(facing_segments) > 0
)
SELECT
    b.c8,
    unnest({b_pairs}) AS rc,
    COALESCE(b.raw_subtype, sb.imputed_cat, '<NULL>') AS subtype,
    b.bld_class,
    s.facing_segments
FROM bld_entities b
LEFT JOIN super_bld sb ON b.building_id = sb.building_id
LEFT JOIN topo_norm s ON b.building_id = s.building_id;