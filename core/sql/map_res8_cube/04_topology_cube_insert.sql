-- core/sql/map_res8_cube/04_topology_cube_insert.sql
-- VERSION ID: 01
-- [TOOL-STATS-01] & [REG-GEO-02] Inserts 5D topology_face_to_face metrics from v_cube_joined_topo into tmp_res8_cube.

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
            SELECT seg.class FROM unnest(facing_segments) AS t(seg)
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
                SELECT seg.distance_pass FROM unnest(facing_segments) AS t(seg)
                ORDER BY CASE WHEN seg.class IN ('service', 'footway') THEN 1 ELSE 0 END ASC, seg.distance_pass ASC
                LIMIT 1
            ) AS VARCHAR
        ),
        'NONE'
    ),
    CAST(COALESCE(len(facing_segments), 0) AS VARCHAR),
    COUNT(*)::BIGINT,
    SUM(CASE WHEN facing_segments IS NOT NULL AND len(facing_segments) > 0 THEN 1 ELSE 0 END)::BIGINT,
    0::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[]
FROM v_cube_joined_topo
GROUP BY 1, 2, 3, 7, 8, 9, 10, 11;