-- core/sql/topology_face_to_face/01_direct_and_fallback_matches.sql
-- VERSION ID: 01
-- [REG-GEO-02] & [REG-GEO-04] H3 Res 9 macro_h3 EQUI-JOIN for direct ray hits and 1st-curtain blind-spot fallback.

CREATE OR REPLACE TEMP VIEW v_topo_raw_matches AS
WITH bld_macro AS (
    SELECT
        {bld_id_expr} AS building_id, geometry AS bld_geom,
        ST_XMin(geometry) AS xmin, ST_XMax(geometry) AS xmax,
        ST_YMin(geometry) AS ymin, ST_YMax(geometry) AS ymax,
        unnest({bld_h3_col}) AS macro_h3
    FROM {bld_expr}
    WHERE geometry IS NOT NULL AND {bld_h3_col} IS NOT NULL
),
rays_macro AS (
    SELECT
        segment_id, class, pass_level, ray_h3_res14, ray_pt_3812,
        ST_X(ray_pt_3812) AS rx, ST_Y(ray_pt_3812) AS ry,
        h3_to_parent_macro(ray_h3_res14, {active_res}) AS macro_h3
    FROM {out_table_a}
),
direct_matches AS (
    SELECT b.building_id, b.bld_geom, r.segment_id, r.class, r.ray_h3_res14, r.pass_level
    FROM bld_macro b JOIN rays_macro r ON b.macro_h3 = r.macro_h3
    WHERE r.rx >= b.xmin AND r.rx <= b.xmax AND r.ry >= b.ymin AND r.ry <= b.ymax
      AND ST_Contains(b.bld_geom, r.ray_pt_3812)
),
fallback_first_curtain AS (
    SELECT b.building_id, b.bld_geom, r.segment_id, r.class, r.ray_h3_res14, r.pass_level
    FROM bld_macro b JOIN rays_macro r ON b.macro_h3 = r.macro_h3
    JOIN tmp_roads_base rb ON r.segment_id = rb.segment_id
    WHERE b.building_id NOT IN (SELECT DISTINCT building_id FROM direct_matches)
      AND r.rx >= b.xmin - 5.0 AND r.rx <= b.xmax + 5.0 AND r.ry >= b.ymin - 5.0 AND r.ry <= b.ymax + 5.0
      AND ST_DWithin(b.bld_geom, r.ray_pt_3812, 5.0) AND ST_DWithin(b.bld_geom, rb.geometry, 15.0)
)
SELECT
    building_id, bld_geom, segment_id, class, ray_h3_res14, pass_level,
    MIN(pass_level) OVER (PARTITION BY building_id, segment_id) AS best_pass
FROM (SELECT * FROM direct_matches UNION ALL SELECT * FROM fallback_first_curtain);