-- core/sql/build_isochrones_routing.sql
-- VERSION ID: 08
-- [GLOBAL-ARC-47] Pure I/O Valhalla WKB Extraction & Island Detection.
-- [GLOBAL-ARC-10] & [GLOBAL-ARC-37] Strict EPSG:3812 CRS type preservation & always_xy = true.
-- [GLOBAL-ARC-45] Zero LIST/ARRAY, Zero UNNEST.
-- [GLOBAL-ARC-50] Strictly sorted by (origin_h3_cell, costing, contour).
WITH valhalla_api AS (
    SELECT
        origin_h3_cell,
        valhalla_isochrone_wkb_udf(lon, lat, '{costing}', {contour}, '{opts_str}') AS geom_wkb
    FROM tmp_chunk_origins
),
geoms AS (
    SELECT
        origin_h3_cell,
        '{costing}' AS costing,
        {contour} AS contour,
        ST_Multi(ST_MakeValid(ST_Transform(ST_GeomFromWKB(geom_wkb), 'OGC:CRS84', 'EPSG:3812', true))) AS geom_valhalla
    FROM valhalla_api
    WHERE geom_wkb IS NOT NULL
)
SELECT
    origin_h3_cell,
    costing,
    contour,
    geom_valhalla::GEOMETRY('EPSG:3812') AS geom_valhalla,
    ((ST_Area(geom_valhalla) / 1000000.0) / contour) < {island_threshold} AS is_island
FROM geoms
WHERE ST_IsEmpty(geom_valhalla) = FALSE
ORDER BY origin_h3_cell, costing, contour;