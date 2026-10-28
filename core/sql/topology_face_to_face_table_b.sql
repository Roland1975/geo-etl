-- core/sql/topology_face_to_face_table_b.sql
-- VERSION ID: 05
-- [REG-GEO-02], [REG-GEO-04] & [GLOBAL-ARC-23] H3 Res 9 macro_h3 EQUI-JOIN via C++ Bitwise Macro, Cartesian BBOX pre-filter & 1-N occlusion resolution on entity_id.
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
matches AS (
    SELECT
        b.building_id,
        r.segment_id,
        r.class,
        r.ray_h3_res14,
        r.pass_level,
        MIN(r.pass_level) OVER(PARTITION BY b.building_id, r.segment_id) AS best_pass
    FROM bld_macro b
    JOIN rays_macro r ON b.macro_h3 = r.macro_h3
    WHERE r.rx >= b.xmin AND r.rx <= b.xmax
      AND r.ry >= b.ymin AND r.ry <= b.ymax
      AND ST_Contains(b.bld_geom, r.ray_pt_3812)
),
filtered_matches AS (
    SELECT
        building_id,
        segment_id,
        FIRST(class) AS class,
        FIRST(ray_h3_res14) AS anchor_h3_res14,
        best_pass AS distance_pass
    FROM matches
    WHERE pass_level = best_pass
    GROUP BY building_id, segment_id, best_pass
)
SELECT
    building_id,
    list(
        {{
            'segment_id': segment_id,
            'class': class,
            'distance_pass': distance_pass,
            'anchor_h3_res14': anchor_h3_res14
        }}
    ) AS facing_segments
FROM filtered_matches
GROUP BY building_id;