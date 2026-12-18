-- core/sql/enrich_gtfs_layer_res12/01_gtfs_snapping_and_nuisances.sql
-- [REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-49] & [GLOBAL-ARC-50] GTFS corridor/stop snapping and 3 transit linear nuisances on h3_res8 halo.

CREATE OR REPLACE TEMP TABLE tmp_gtfs_magnet_routes AS
WITH route_segs AS (
    SELECT {route_id_expr}::VARCHAR AS route_id, {route_type_case_sql} AS r_mode, h3_cell AS h3_r9, geometry,
        ST_XMin(geometry) AS xmin, ST_XMax(geometry) AS xmax, ST_YMin(geometry) AS ymin, ST_YMax(geometry) AS ymax
    FROM {flt_route_expr}
    WHERE {route_enabled_sql} AND geometry IS NOT NULL AND h3_cell > 0 AND ({route_type_case_sql}) IN ('route_tram', 'route_bus')
),
route_r9_rings AS (
    SELECT h3_r9, unnest(h3_grid_disk_udf(h3_r9, 1))::BIGINT AS ring_r9
    FROM (SELECT DISTINCT h3_r9 FROM route_segs)
)
SELECT m.h3_res12, COUNT(DISTINCT r.route_id)::SMALLINT AS n_routes,
    COALESCE(BOOL_OR(r.r_mode = 'route_tram'), FALSE)::BOOLEAN AS has_tram,
    COALESCE(BOOL_OR(r.r_mode = 'route_bus'), FALSE)::BOOLEAN AS has_bus
FROM route_segs r JOIN route_r9_rings rr ON r.h3_r9 = rr.h3_r9 JOIN tmp_road_magnets m ON m.h3_res9 = rr.ring_r9
WHERE m.is_in_toi AND m.h3_res9 > 0
  AND m.x_3812 BETWEEN r.xmin - {route_bbox_pad_m} AND r.xmax + {route_bbox_pad_m}
  AND m.y_3812 BETWEEN r.ymin - {route_bbox_pad_m} AND r.ymax + {route_bbox_pad_m}
  AND ST_DWithin(m.pt_0d_3812, r.geometry, {route_snap_max_dist_m})
GROUP BY m.h3_res12;

CREATE OR REPLACE TEMP TABLE tmp_gtfs_stop_links AS
WITH raw_stops_0 AS (
    SELECT {stop_id_expr}::VARCHAR AS entity_id, COALESCE(has_name, TRUE)::BOOLEAN AS has_name,
        COALESCE(CAST(misc.operator AS VARCHAR), '{stop_default_op}') AS primary_cat, COALESCE(CAST(misc.route_type AS VARCHAR), '{stop_default_type}') AS secondary_cat,
        CAST(misc.name AS VARCHAR) AS name_fr, CAST(misc.name AS VARCHAR) AS name_nl, h3_cell AS h3_r9, ST_Centroid(geometry) AS pt_3812
    FROM {flt_stop_expr} WHERE {stop_enabled_sql} AND geometry IS NOT NULL AND h3_cell > 0
),
raw_stops AS MATERIALIZED (SELECT *, ST_X(pt_3812) AS sx, ST_Y(pt_3812) AS sy FROM raw_stops_0),
stop_r9_rings AS (
    SELECT h3_r9, unnest(h3_grid_disk_udf(h3_r9, 1))::BIGINT AS ring_r9
    FROM (SELECT DISTINCT h3_r9 FROM raw_stops)
),
stop_cands AS (
    SELECT s.entity_id, m.street_fr, m.street_nl, m.segment_id, m.magnet_id, m.h3_res12, m.h3_res11, m.h3_res9, ROUND(ST_Distance(s.pt_3812, m.pt_0d_3812), 2)::DOUBLE AS dist_m
    FROM raw_stops s JOIN stop_r9_rings sr ON s.h3_r9 = sr.h3_r9 JOIN tmp_road_magnets m ON m.h3_res9 = sr.ring_r9
    WHERE m.h3_res9 > 0 AND s.sx BETWEEN m.x_3812 - {stop_snap_max_dist_m} AND m.x_3812 + {stop_snap_max_dist_m}
      AND s.sy BETWEEN m.y_3812 - {stop_snap_max_dist_m} AND m.y_3812 + {stop_snap_max_dist_m} AND ST_DWithin(s.pt_3812, m.pt_0d_3812, {stop_snap_max_dist_m})
    QUALIFY row_number() OVER (PARTITION BY s.entity_id ORDER BY ST_Distance(s.pt_3812, m.pt_0d_3812) ASC, m.h3_res12 ASC, m.segment_id ASC) = 1
)
SELECT s.entity_id, s.has_name, s.primary_cat, s.secondary_cat,
    ('stop_' || LOWER(REGEXP_REPLACE(s.primary_cat, '[^a-zA-Z0-9]+', '_', 'g')) || '__' || LOWER(s.secondary_cat))::VARCHAR AS tuple_slug,
    s.name_fr, s.name_nl, c.street_fr, c.street_nl, c.segment_id, c.magnet_id,
    CASE WHEN c.magnet_id IS NOT NULL THEN [c.magnet_id] ELSE []::VARCHAR[] END AS magnet_ids,
    c.h3_res12, c.h3_res11, COALESCE(c.h3_res9, s.h3_r9) AS h3_res9, c.dist_m
FROM raw_stops s LEFT JOIN stop_cands c ON s.entity_id = c.entity_id;

CREATE OR REPLACE TABLE {out_magnet_features_table} AS
WITH r9_div AS (SELECT h3_res9, ARG_MIN(div_hash_id, h3_res12) AS div_hash_id FROM tmp_road_magnets WHERE div_hash_id > 0 GROUP BY 1)
SELECT u.entity_id::VARCHAR AS entity_id, 'TRANSIT_STOP'::VARCHAR AS entity_role, 'transit'::VARCHAR AS theme, 'stop'::VARCHAR AS type,
    COALESCE(u.has_name, FALSE)::BOOLEAN AS has_name, FALSE::BOOLEAN AS has_bosa_address, FALSE::BOOLEAN AS has_explicit_brand,
    u.primary_cat::VARCHAR AS primary_cat, u.secondary_cat::VARCHAR AS secondary_cat, u.tuple_slug::VARCHAR AS tuple_slug,
    u.name_fr::VARCHAR AS name_fr, u.name_nl::VARCHAR AS name_nl, u.street_fr::VARCHAR AS street_fr, u.street_nl::VARCHAR AS street_nl,
    NULL::VARCHAR AS house_number, NULL::VARCHAR AS unit, NULL::VARCHAR AS postcode,
    u.segment_id::VARCHAR AS segment_id, u.magnet_id::VARCHAR AS magnet_id, u.magnet_ids::VARCHAR[] AS magnet_ids,
    COALESCE(u.h3_res12, 0)::BIGINT AS h3_res12, COALESCE(u.h3_res11, 0)::BIGINT AS h3_res11, u.h3_res9::BIGINT AS h3_res9,
    COALESCE(m.div_hash_id, rd.div_hash_id, 0)::BIGINT AS div_hash_id, u.dist_m::DOUBLE AS dist_centroid_m, u.dist_m::DOUBLE AS dist_facade_m
FROM tmp_gtfs_stop_links u LEFT JOIN tmp_road_magnets m ON u.h3_res12 = m.h3_res12 LEFT JOIN r9_div rd ON u.h3_res9 = rd.h3_res9
ORDER BY COALESCE(u.h3_res12, 0) ASC, entity_role ASC, u.entity_id ASC;

CREATE OR REPLACE TABLE {out_nuisances_table} AS
WITH r8_grid AS (SELECT h3_res8, unnest(h3_grid_disk_udf(h3_res8, {halo_ring_k}))::BIGINT AS nbr_r8 FROM (SELECT DISTINCT h3_res8 FROM tmp_road_magnets WHERE is_in_toi AND h3_res8 > 0)),
layer_raw AS (
    SELECT 1::SMALLINT AS lid, r8, {fb_rl}::DOUBLE AS fb, geometry AS g FROM tmp_nuis_routes WHERE route_type IN ({rl_vals}) AND geometry IS NOT NULL
    UNION ALL SELECT 2::SMALLINT, r8, {fb_tr}::DOUBLE, geometry FROM tmp_nuis_routes WHERE route_type IN ({tr_vals}) AND geometry IS NOT NULL
    UNION ALL SELECT 3::SMALLINT, r8, {fb_bu}::DOUBLE, geometry FROM tmp_nuis_routes WHERE route_type IN ({bu_vals}) AND geometry IS NOT NULL
),
layer_r8 AS MATERIALIZED (
    SELECT lid, r8, fb, g, ST_XMin(g) AS xmin, ST_XMax(g) AS xmax, ST_YMin(g) AS ymin, ST_YMax(g) AS ymax
    FROM (SELECT lid, r8, fb, ST_Union_Agg(g) AS g FROM layer_raw GROUP BY 1, 2, 3) WHERE g IS NOT NULL AND NOT ST_IsEmpty(g)
),
k0 AS MATERIALIZED (SELECT m.h3_res12, l.lid, LEAST(l.fb, ST_Distance(m.pt_0d_3812, l.g)) AS d0 FROM tmp_road_magnets m JOIN layer_r8 l ON m.h3_res8 = l.r8 WHERE m.is_in_toi),
halo_d AS (
    SELECT m.h3_res12, l.lid, MIN(ST_Distance(m.pt_0d_3812, l.g)) AS dh
    FROM tmp_road_magnets m JOIN r8_grid g ON m.h3_res8 = g.h3_res8 AND g.nbr_r8 != m.h3_res8 JOIN layer_r8 l ON g.nbr_r8 = l.r8
    LEFT JOIN k0 ON m.h3_res12 = k0.h3_res12 AND l.lid = k0.lid
    WHERE m.is_in_toi AND SQRT(GREATEST(0.0, l.xmin - m.x_3812, m.x_3812 - l.xmax) * GREATEST(0.0, l.xmin - m.x_3812, m.x_3812 - l.xmax) + GREATEST(0.0, l.ymin - m.y_3812, m.y_3812 - l.ymax) * GREATEST(0.0, l.ymin - m.y_3812, m.y_3812 - l.ymax)) < COALESCE(k0.d0, l.fb)
    GROUP BY 1, 2
),
pivoted AS (SELECT h3_res12, MIN(d) FILTER (WHERE lid = 1) AS d1, MIN(d) FILTER (WHERE lid = 2) AS d2, MIN(d) FILTER (WHERE lid = 3) AS d3 FROM (SELECT h3_res12, lid, d0 AS d FROM k0 UNION ALL SELECT h3_res12, lid, dh AS d FROM halo_d) GROUP BY 1),
stop_agg AS (SELECT magnet_id, COUNT(DISTINCT entity_id)::SMALLINT AS n_stops FROM tmp_gtfs_stop_links WHERE magnet_id IS NOT NULL GROUP BY 1),
rt_agg AS (SELECT h3_res12, MAX(n_routes)::SMALLINT AS n_routes, BOOL_OR(has_tram)::BOOLEAN AS has_tram, BOOL_OR(has_bus)::BOOLEAN AS has_bus FROM tmp_gtfs_magnet_routes GROUP BY 1)
SELECT m.magnet_id::VARCHAR AS magnet_id, m.h3_res12::BIGINT AS h3_res12, m.h3_res9::BIGINT AS h3_res9, m.h3_res8::BIGINT AS h3_res8,
    COALESCE(s.n_stops, 0)::SMALLINT AS n_stops, COALESCE(rt.n_routes, 0)::SMALLINT AS n_routes,
    COALESCE(rt.has_tram, FALSE)::BOOLEAN AS has_tram, COALESCE(rt.has_bus, FALSE)::BOOLEAN AS has_bus,
    ROUND(LEAST({fb_rl}, COALESCE(p.d1, {fb_rl})), 1)::DOUBLE AS dist_rail_track_m,
    ROUND(LEAST({fb_tr}, COALESCE(p.d2, {fb_tr})), 1)::DOUBLE AS dist_tram_track_m,
    ROUND(LEAST({fb_bu}, COALESCE(p.d3, {fb_bu})), 1)::DOUBLE AS dist_bus_route_m
FROM tmp_road_magnets m LEFT JOIN stop_agg s ON m.magnet_id = s.magnet_id LEFT JOIN rt_agg rt ON m.h3_res12 = rt.h3_res12 LEFT JOIN pivoted p ON m.h3_res12 = p.h3_res12
WHERE m.is_in_toi ORDER BY m.h3_res12 ASC;
