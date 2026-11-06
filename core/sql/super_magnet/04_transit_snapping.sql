-- core/sql/super_magnet/04_transit_snapping.sql
-- VERSION ID: 01
-- [REG-SUPER-01] Snaps transit routes and stops to H3 Res 12 road magnets via Res 9 Ring 1.

CREATE OR REPLACE TEMP TABLE tmp_mag_ring9 AS
SELECT magnet_id, h3_res12, h3_res11, h3_res9, segment_id, road_class, street_fr, street_nl, street_norm_fr, street_norm_nl,
    pt_0d_3812, x_3812, y_3812, unnest(h3_grid_disk_udf(h3_res9, 1))::BIGINT AS ring_r9
FROM tmp_road_magnets;

CREATE OR REPLACE TEMP TABLE tmp_magnet_routes AS
WITH route_segs AS (
    SELECT {route_id_expr}::VARCHAR AS route_id,
        CASE COALESCE(CAST(misc.route_type AS VARCHAR), '') WHEN '0' THEN 'route_tram' WHEN '1' THEN 'route_metro'
            WHEN '2' THEN 'route_rail' WHEN '3' THEN 'route_bus' ELSE COALESCE(CAST(misc.route_type AS VARCHAR), 'route_bus') END AS r_mode,
        h3_cell AS h3_r9, geometry
    FROM {flt_route_expr} WHERE geometry IS NOT NULL
)
SELECT m.h3_res12, COUNT(DISTINCT r.route_id)::SMALLINT AS n_routes,
    COALESCE(BOOL_OR(r.r_mode = 'route_tram'), FALSE)::BOOLEAN AS has_tram,
    COALESCE(BOOL_OR(r.r_mode = 'route_bus'), FALSE)::BOOLEAN AS has_bus
FROM tmp_mag_ring9 m JOIN route_segs r ON m.ring_r9 = r.h3_r9
WHERE r.r_mode IN ('route_tram', 'route_bus') AND ST_DWithin(m.pt_0d_3812, r.geometry, {route_snap_max_dist_m})
GROUP BY m.h3_res12;

CREATE OR REPLACE TEMP TABLE tmp_stop_magnet_links AS
WITH raw_stops AS (
    SELECT {stop_id_expr}::VARCHAR AS entity_id, COALESCE(has_name, TRUE)::BOOLEAN AS has_name,
        COALESCE(CAST(misc.operator AS VARCHAR), 'STIB') AS primary_cat, COALESCE(CAST(misc.route_type AS VARCHAR), 'stop_bus') AS secondary_cat,
        CAST(misc.name AS VARCHAR) AS name_fr, CAST(misc.name AS VARCHAR) AS name_nl, h3_cell AS h3_r9, ST_Centroid(geometry) AS pt_3812
    FROM {flt_stop_expr} WHERE geometry IS NOT NULL
)
SELECT s.entity_id, s.has_name, s.primary_cat, s.secondary_cat,
    ('stop_' || LOWER(REGEXP_REPLACE(s.primary_cat, '[^a-zA-Z0-9]+', '_', 'g')) || '__' || LOWER(s.secondary_cat))::VARCHAR AS tuple_slug,
    s.name_fr, s.name_nl, m.street_fr, m.street_nl, m.segment_id, m.magnet_id,
    CASE WHEN m.magnet_id IS NOT NULL THEN [m.magnet_id] ELSE []::VARCHAR[] END AS magnet_ids,
    m.h3_res12, m.h3_res11, COALESCE(m.h3_res9, s.h3_r9) AS h3_res9, ROUND(ST_Distance(s.pt_3812, m.pt_0d_3812), 2)::DOUBLE AS dist_m
FROM raw_stops s LEFT JOIN tmp_mag_ring9 m ON s.h3_r9 = m.ring_r9 AND ST_DWithin(s.pt_3812, m.pt_0d_3812, {stop_snap_max_dist_m})
QUALIFY row_number() OVER (PARTITION BY s.entity_id ORDER BY ST_Distance(s.pt_3812, m.pt_0d_3812) ASC NULLS LAST, m.h3_res12 ASC) = 1;
