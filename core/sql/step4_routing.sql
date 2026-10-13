-- core/sql/step4_routing.sql
-- VERSION ID: 02
WITH valhalla_api AS (
    SELECT origin_h3_res10, valhalla_isochrone_wkb_udf(lon, lat, '{costing}', {contour}, '{opts_str}') AS geom_wkb
    FROM tmp_chunk_origins
),
geoms AS (
    SELECT 
        origin_h3_res10, '{costing}' AS costing, {contour} AS contour,
        ST_Multi(ST_MakeValid(ST_Transform(ST_GeomFromWKB(geom_wkb), 'OGC:CRS84', 'EPSG:3812'))) AS geom_valhalla
    FROM valhalla_api WHERE geom_wkb IS NOT NULL
),
-- [GLOBAL-ARC-45] Strict Flat Schema: Polyfill and Hull computed together, preparing immediate UNNEST
polyfill AS (
    SELECT 
        origin_h3_res10, costing, contour, geom_valhalla,
        ((ST_Area(geom_valhalla) / 1000000.0) / contour) < {island_threshold} AS is_island,
        h3_polyfill_udf(ST_AsWKB(ST_Transform(geom_valhalla, 'EPSG:3812', 'OGC:CRS84')), 10) AS h3_arr
    FROM geoms
),
flat_matrix AS (
    SELECT 
        origin_h3_res10, costing, contour, geom_valhalla, is_island,
        ST_Multi({hull_expr}) AS geom_h3_hull,
        unnest(h3_arr) AS h3_cell_res10
    FROM polyfill
)
SELECT 
    origin_h3_res10, 
    costing, 
    contour,
    h3_cell_res10,
    h3_to_parent_udf(h3_cell_res10, 9) AS parent_h3_res9,
    geom_valhalla,
    geom_h3_hull,
    is_island
FROM flat_matrix;