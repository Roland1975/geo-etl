-- steps/sql/portal_geojson.sql
-- VERSION ID: 04
WITH unique_isochrones AS (
    SELECT DISTINCT origin_h3_res10, costing, contour
    FROM {cells_source}
),
ranked_isochrones AS (
    SELECT
        origin_h3_res10,
        costing,
        contour,
        row_number() OVER (PARTITION BY costing ORDER BY random()) AS rn
    FROM unique_isochrones
),
sampled_isochrones AS (
    SELECT origin_h3_res10, costing, contour
    FROM ranked_isochrones
    WHERE rn <= {sample_size_per_mode}
),
full_data AS (
    SELECT
        p.origin_h3_res10,
        p.costing,
        p.contour,
        {valhalla_geom_expr} AS geom_valhalla,
        {hull_geom_expr} AS geom_h3_hull,
        {cell_id_expr} AS cell_id
    FROM {cells_source} p
    INNER JOIN sampled_isochrones s
        ON p.origin_h3_res10 = s.origin_h3_res10
       AND p.costing = s.costing
       AND p.contour = s.contour
    {optional_joins}
),
aggregated AS (
    SELECT
        origin_h3_res10,
        costing,
        contour,
        FIRST(geom_valhalla) AS geom_valhalla,
        FIRST(geom_h3_hull) AS geom_official_hull_raw,
        ST_Collect(list(ST_Transform(ST_GeomFromText(h3_to_polygon_wkt(cell_id)), 'OGC:CRS84', 'EPSG:3812'))) AS geom_cells_3812,
        ST_Collect(list(ST_GeomFromText(h3_to_polygon_wkt(cell_id)))) AS geom_cells_wgs84
    FROM full_data
    GROUP BY origin_h3_res10, costing, contour
),
morphed AS (
    SELECT
        origin_h3_res10,
        costing,
        contour,
        COALESCE(geom_valhalla, ST_ConvexHull(geom_cells_3812)) AS geom_valhalla,
        COALESCE(geom_official_hull_raw, ST_ConvexHull(geom_cells_3812)) AS geom_official_hull,
        geom_cells_wgs84,
        ST_GeomFromWKB(concave_hull_wkb(ST_AsWKB(geom_cells_3812), 0.15)) AS geom_concave_balanced,
        ST_GeomFromWKB(concave_hull_wkb(ST_AsWKB(geom_cells_3812), 0.05)) AS geom_concave_tight,
        ST_GeomFromWKB(simplify_wkb(concave_hull_wkb(ST_AsWKB(geom_cells_3812), 0.05), 25.0)) AS geom_concave_smooth
    FROM aggregated
)
SELECT
    printf('%x', origin_h3_res10),
    costing,
    contour,
    ST_AsGeoJSON(ST_Transform(geom_valhalla, 'EPSG:3812', 'OGC:CRS84')),
    ST_AsGeoJSON(ST_Transform(geom_official_hull, 'EPSG:3812', 'OGC:CRS84')),
    ST_AsGeoJSON(ST_Transform(geom_concave_balanced, 'EPSG:3812', 'OGC:CRS84')),
    ST_AsGeoJSON(ST_Transform(geom_concave_tight, 'EPSG:3812', 'OGC:CRS84')),
    ST_AsGeoJSON(ST_Transform(geom_concave_smooth, 'EPSG:3812', 'OGC:CRS84')),
    ST_AsGeoJSON(geom_cells_wgs84),
    ROUND(ST_Area(geom_valhalla) / 1000000.0, 3),
    ROUND(ST_Area(geom_official_hull) / 1000000.0, 3),
    ROUND(ST_Area(geom_concave_balanced) / 1000000.0, 3),
    ROUND(ST_Area(geom_concave_tight) / 1000000.0, 3),
    ROUND(ST_Area(geom_concave_smooth) / 1000000.0, 3)
FROM morphed
ORDER BY costing, contour