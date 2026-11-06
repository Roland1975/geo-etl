-- core/sql/super_magnet/12_daas_nuisance_targets.sql
-- VERSION ID: 01
-- [REG-SUPER-01] Builds highway_access_targets and computes 5 Euclidean 0D/2D nuisance distances.

CREATE OR REPLACE TABLE {out_highway_targets_table} AS
WITH raw_hw AS (
    SELECT {hw_id_expr}::VARCHAR AS entity_id, 'road_' || CAST(misc.class AS VARCHAR) AS target_slug,
        ST_Centroid(geometry) AS pt_3812, ST_Transform(ST_Centroid(geometry), 'EPSG:3812', 'OGC:CRS84', true) AS pt_wgs84
    FROM {hw_road_expr} WHERE geometry IS NOT NULL AND CAST(misc.class AS VARCHAR) IN ('motorway', 'trunk', 'primary', 'secondary')
),
indexed_hw AS (
    SELECT h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), 12)::BIGINT AS target_res12, target_slug, entity_id,
        ST_X(pt_3812)::DOUBLE AS x_3812, ST_Y(pt_3812)::DOUBLE AS y_3812, ST_X(pt_wgs84)::DOUBLE AS lon, ST_Y(pt_wgs84)::DOUBLE AS lat
    FROM raw_hw
)
SELECT target_res12, h3_to_parent_macro(target_res12, 9)::BIGINT AS target_res9, h3_to_parent_macro(target_res12, 8)::BIGINT AS target_res8,
    target_slug, FIRST(entity_id) AS entity_id, FIRST(x_3812) AS x_3812, FIRST(y_3812) AS y_3812, FIRST(lon) AS lon, FIRST(lat) AS lat
FROM indexed_hw WHERE target_res12 IS NOT NULL AND target_res12 > 0 GROUP BY target_res12, target_slug ORDER BY target_slug, target_res12;

CREATE OR REPLACE TEMP TABLE tmp_daas_nuisance_res12 AS
WITH u_geom AS (
    SELECT (SELECT ST_Union_Agg(geometry) FROM {hw_road_expr} WHERE CAST(misc.class AS VARCHAR) IN ('motorway', 'trunk')) AS g_mw,
        (SELECT ST_Union_Agg(geometry) FROM {hw_road_expr} WHERE CAST(misc.class AS VARCHAR) = 'primary') AS g_pr,
        (SELECT ST_Union_Agg(geometry) FROM {flt_route_expr} WHERE CAST(misc.route_type AS VARCHAR) IN ('2', 'route_rail', 'rail')) AS g_rl,
        (SELECT ST_Union_Agg(geometry) FROM tmp_master_buildings WHERE raw_subtype = 'industrial') AS g_in,
        (SELECT ST_Union_Agg(ST_Point(m.x_3812, m.y_3812)) FROM tmp_poi_magnet_links p JOIN tmp_road_magnets m ON p.h3_res12 = m.h3_res12 WHERE p.primary_cat IN ('bar', 'pub', 'nightclub')) AS g_nl
)
SELECT m.h3_res12,
    ROUND(COALESCE(ST_Distance(m.pt_0d_3812, u.g_mw), {fb_mw}), 1)::DOUBLE AS dist_motorway_track_m,
    ROUND(COALESCE(ST_Distance(m.pt_0d_3812, u.g_pr), {fb_pr}), 1)::DOUBLE AS dist_primary_track_m,
    ROUND(COALESCE(ST_Distance(m.pt_0d_3812, u.g_rl), {fb_rl}), 1)::DOUBLE AS dist_rail_track_m,
    ROUND(COALESCE(ST_Distance(m.pt_0d_3812, u.g_in), {fb_in}), 1)::DOUBLE AS dist_industrial_m,
    ROUND(COALESCE(ST_Distance(m.pt_0d_3812, u.g_nl), {fb_nl}), 1)::DOUBLE AS dist_nightlife_m
FROM tmp_road_magnets m CROSS JOIN u_geom u;
