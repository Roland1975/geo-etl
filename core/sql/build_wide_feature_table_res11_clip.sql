-- core/sql/build_wide_feature_table_res11_clip.sql
-- VERSION ID: 01
-- [REG-WIDE-01], [REG-SUPER-01] & [GLOBAL-ARC-10] Subdivides eligible Res 10 cells into Res 11 and resolves orphan flags.

CREATE OR REPLACE TEMP TABLE tmp_target_res11 AS
WITH unnested_children AS (
    SELECT
        unnest(h3_to_children_udf(h3_res10, 11))::BIGINT AS h3_res11,
        h3_res10::BIGINT AS h3_res10,
        h3_res9::BIGINT AS h3_res9,
        h3_res8::BIGINT AS h3_res8,
        accessibility_flags
    FROM {context_res10_expr}
    {elig_filter}
),
projected_cells AS (
    SELECT
        h3_res11,
        h3_res10,
        h3_res9,
        h3_res8,
        accessibility_flags,
        ST_Transform(
            ST_GeomFromText(h3_to_polygon_wkt(h3_res11)),
            'OGC:CRS84',
            'EPSG:3812',
            true
        ) AS cell11_geom
    FROM unnested_children
    WHERE h3_res11 IS NOT NULL AND h3_res11 > 0
)
SELECT
    h3_res11,
    h3_res10,
    h3_res9,
    h3_res8,
    accessibility_flags,
    cell11_geom,
    ST_XMin(cell11_geom) AS xmin,
    ST_XMax(cell11_geom) AS xmax,
    ST_YMin(cell11_geom) AS ymin,
    ST_YMax(cell11_geom) AS ymax
FROM projected_cells;