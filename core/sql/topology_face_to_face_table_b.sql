-- core/sql/topology_face_to_face_table_b.sql
-- VERSION ID: 07
-- [REG-GEO-02], [REG-GEO-04] & [GLOBAL-ARC-23] H3 Res 9 macro_h3 EQUI-JOIN, 1st-curtain blind-spot fallback (<=15m), street_fr/street_nl & hierarchical road-class ordering.
WITH bld_macro AS (
    SELECT
        {bld_id_expr} AS building_id,
        geometry AS bld_geom,
        ST_XMin(geometry) AS xmin,
        ST_XMax(geometry) AS xmax,
        ST_YMin(geometry) AS ymin,
        ST_YMax(geometry) AS ymax,
        unnest({bld_h3_col}) AS macro_h3
    FROM {bld_expr}
    WHERE geometry IS NOT NULL AND {bld_h3_col} IS NOT NULL
),
rays_macro AS (
    SELECT
        segment_id,
        class,
        pass_level,
        ray_h3_res14,
        ray_pt_3812,
        ST_X(ray_pt_3812) AS rx,
        ST_Y(ray_pt_3812) AS ry,
        h3_to_parent_macro(ray_h3_res14, {active_res}) AS macro_h3
    FROM {out_table_a}
),
direct_matches AS (
    SELECT
        b.building_id,
        b.bld_geom,
        r.segment_id,
        r.class,
        r.ray_h3_res14,
        r.pass_level
    FROM bld_macro b
    JOIN rays_macro r ON b.macro_h3 = r.macro_h3
    WHERE r.rx >= b.xmin AND r.rx <= b.xmax
      AND r.ry >= b.ymin AND r.ry <= b.ymax
      AND ST_Contains(b.bld_geom, r.ray_pt_3812)
),
fallback_first_curtain AS (
    SELECT
        b.building_id,
        b.bld_geom,
        r.segment_id,
        r.class,
        r.ray_h3_res14,
        r.pass_level
    FROM bld_macro b
    JOIN rays_macro r ON b.macro_h3 = r.macro_h3
    JOIN tmp_roads_base rb ON r.segment_id = rb.segment_id
    WHERE b.building_id NOT IN (SELECT DISTINCT building_id FROM direct_matches)
      AND r.rx >= b.xmin - 5.0 AND r.rx <= b.xmax + 5.0
      AND r.ry >= b.ymin - 5.0 AND r.ry <= b.ymax + 5.0
      AND ST_DWithin(b.bld_geom, r.ray_pt_3812, 5.0)
      AND ST_DWithin(b.bld_geom, rb.geometry, 15.0)
),
matches AS (
    SELECT
        building_id,
        bld_geom,
        segment_id,
        class,
        ray_h3_res14,
        pass_level,
        MIN(pass_level) OVER (PARTITION BY building_id, segment_id) AS best_pass
    FROM (
        SELECT * FROM direct_matches
        UNION ALL
        SELECT * FROM fallback_first_curtain
    )
),
filtered_matches AS (
    SELECT
        m.building_id,
        m.segment_id,
        FIRST(m.class) AS class,
        FIRST(rb.street_fr) AS street_fr,
        FIRST(rb.street_nl) AS street_nl,
        FIRST(m.ray_h3_res14) AS anchor_h3_res14,
        m.best_pass AS distance_pass,
        ROUND(MIN(ST_Distance(m.bld_geom, rb.geometry)), 1)::DOUBLE AS distance_m
    FROM matches m
    LEFT JOIN tmp_roads_base rb ON m.segment_id = rb.segment_id
    WHERE m.pass_level = m.best_pass
    GROUP BY m.building_id, m.segment_id, m.best_pass
)
SELECT
    building_id,
    list(
        {{
            'segment_id': segment_id,
            'class': class,
            'street_fr': street_fr,
            'street_nl': street_nl,
            'distance_pass': distance_pass,
            'distance_m': COALESCE(distance_m, 0.0)::DOUBLE,
            'anchor_h3_res14': anchor_h3_res14
        }}
        ORDER BY
            CASE WHEN class IN ('service', 'footway') THEN 1 ELSE 0 END ASC,
            distance_pass ASC,
            CASE class
                WHEN 'primary' THEN 1 WHEN 'trunk' THEN 2 WHEN 'secondary' THEN 3
                WHEN 'tertiary' THEN 4 WHEN 'residential' THEN 5 WHEN 'living_street' THEN 6
                WHEN 'pedestrian' THEN 7 WHEN 'unclassified' THEN 8 WHEN 'service' THEN 9
                ELSE 10
            END ASC,
            distance_m ASC,
            segment_id ASC
    ) AS facing_segments
FROM filtered_matches
GROUP BY building_id;