-- core/sql/map_res8_cube_topology.sql
-- VERSION ID: 03
-- [TOOL-STATS-01], [REG-GEO-02] & [REG-SUPER-01] Maps 5D topology_face_to_face with imputed SuperEntity subtype inheritance and hierarchical road priority.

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
        regexp_replace(building_id::VARCHAR, '_[0-9a-f]+_[0-9]+$', '') AS building_id,
        facing_segments
    FROM read_parquet('{store_pq}')
    WHERE facing_segments IS NOT NULL AND len(facing_segments) > 0
),
joined_topo AS (
    SELECT
        b.c8,
        unnest({b_pairs}) AS rc,
        COALESCE(b.raw_subtype, sb.imputed_cat, '<NULL>') AS subtype,
        b.bld_class,
        s.facing_segments
    FROM bld_entities b
    LEFT JOIN super_bld sb ON b.building_id = sb.building_id
    LEFT JOIN topo_norm s ON b.building_id = s.building_id
)
INSERT INTO tmp_res8_cube
SELECT
    c8,
    rc.r::INTEGER,
    rc.c::BIGINT,
    'topology_face_to_face',
    'topology_face_to_face',
    'multi_dim',
    subtype,
    bld_class,
    COALESCE(
        (
            SELECT seg.class
            FROM unnest(facing_segments) AS t(seg)
            ORDER BY
                CASE WHEN seg.class IN ('service', 'footway') THEN 1 ELSE 0 END ASC,
                seg.distance_pass ASC,
                CASE seg.class
                    WHEN 'primary' THEN 1 WHEN 'trunk' THEN 2 WHEN 'secondary' THEN 3
                    WHEN 'tertiary' THEN 4 WHEN 'residential' THEN 5 WHEN 'living_street' THEN 6
                    WHEN 'pedestrian' THEN 7 WHEN 'unclassified' THEN 8 WHEN 'service' THEN 9
                    ELSE 10
                END ASC
            LIMIT 1
        ),
        'ISOLATED'
    ),
    COALESCE(
        CAST(
            (
                SELECT seg.distance_pass
                FROM unnest(facing_segments) AS t(seg)
                ORDER BY
                    CASE WHEN seg.class IN ('service', 'footway') THEN 1 ELSE 0 END ASC,
                    seg.distance_pass ASC
                LIMIT 1
            ) AS VARCHAR
        ),
        'NONE'
    ),
    CAST(COALESCE(len(facing_segments), 0) AS VARCHAR),
    COUNT(*)::BIGINT,
    SUM(CASE WHEN facing_segments IS NOT NULL AND len(facing_segments) > 0 THEN 1 ELSE 0 END)::BIGINT,
    0::BIGINT,
    0::BIGINT,
    0::BIGINT,
    0::BIGINT,
    []::BIGINT[]
FROM joined_topo
GROUP BY 1, 2, 3, 7, 8, 9, 10, 11;