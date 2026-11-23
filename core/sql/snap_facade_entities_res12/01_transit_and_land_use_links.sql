-- core/sql/snap_facade_entities_res12/01_transit_and_land_use_links.sql
-- [REG-SUPER-01] Worker-scoped transit routes/stops & simplified BBOX-pruned land_use ST_Boundary links per h3_res8 block.

CREATE OR REPLACE TEMP TABLE tmp_mag_ring9 AS
SELECT magnet_id, h3_res12, h3_res11, h3_res9, h3_res8, div_hash_id, segment_id, road_class, street_fr, street_nl,
    street_norm_fr, street_norm_nl, all_norms_fr, all_norms_nl, pt_0d_3812, x_3812, y_3812,
    unnest(h3_grid_disk_udf(h3_res9, 1))::BIGINT AS ring_r9
FROM {magnets_src_expr} WHERE {mag_halo_r8_filter};

CREATE OR REPLACE TEMP TABLE tmp_magnet_routes AS
WITH route_segs AS (
    SELECT {route_id_expr}::VARCHAR AS route_id,
        CASE COALESCE(CAST(misc.route_type AS VARCHAR), '') WHEN '0' THEN 'route_tram' WHEN '1' THEN 'route_metro'
            WHEN '2' THEN 'route_rail' WHEN '3' THEN 'route_bus' ELSE COALESCE(CAST(misc.route_type AS VARCHAR), 'route_bus') END AS r_mode,
        h3_cell AS h3_r9, geometry, ST_XMin(geometry) AS xmin, ST_XMax(geometry) AS xmax, ST_YMin(geometry) AS ymin, ST_YMax(geometry) AS ymax
    FROM {flt_route_expr} WHERE {route_enabled_sql} AND geometry IS NOT NULL AND {halo_r8_filter}
)
SELECT m.h3_res12, COUNT(DISTINCT r.route_id)::SMALLINT AS n_routes,
    COALESCE(BOOL_OR(r.r_mode = 'route_tram'), FALSE)::BOOLEAN AS has_tram,
    COALESCE(BOOL_OR(r.r_mode = 'route_bus'), FALSE)::BOOLEAN AS has_bus
FROM tmp_mag_ring9 m JOIN route_segs r ON m.ring_r9 = r.h3_r9
WHERE {mag_owner_r8_filter} AND r.r_mode IN ('route_tram', 'route_bus')
  AND m.x_3812 BETWEEN r.xmin - {route_bbox_pad_m} AND r.xmax + {route_bbox_pad_m}
  AND m.y_3812 BETWEEN r.ymin - {route_bbox_pad_m} AND r.ymax + {route_bbox_pad_m}
  AND ST_DWithin(m.pt_0d_3812, r.geometry, {route_snap_max_dist_m})
GROUP BY m.h3_res12;

CREATE OR REPLACE TEMP TABLE tmp_stop_magnet_links AS
WITH raw_stops_0 AS (
    SELECT {stop_id_expr}::VARCHAR AS entity_id, COALESCE(has_name, TRUE)::BOOLEAN AS has_name,
        COALESCE(CAST(misc.operator AS VARCHAR), 'STIB') AS primary_cat, COALESCE(CAST(misc.route_type AS VARCHAR), 'stop_bus') AS secondary_cat,
        CAST(misc.name AS VARCHAR) AS name_fr, CAST(misc.name AS VARCHAR) AS name_nl, h3_cell AS h3_r9, ST_Centroid(geometry) AS pt_3812
    FROM {flt_stop_expr} WHERE {stop_enabled_sql} AND geometry IS NOT NULL AND {owner_r8_filter}
),
raw_stops AS (SELECT *, ST_X(pt_3812) AS sx, ST_Y(pt_3812) AS sy FROM raw_stops_0),
stop_cands AS (
    SELECT s.entity_id, m.street_fr, m.street_nl, m.segment_id, m.magnet_id, m.h3_res12, m.h3_res11, m.h3_res9, ROUND(ST_Distance(s.pt_3812, m.pt_0d_3812), 2)::DOUBLE AS dist_m
    FROM raw_stops s JOIN tmp_mag_ring9 m ON s.h3_r9 = m.ring_r9
    WHERE s.sx BETWEEN m.x_3812 - {stop_snap_max_dist_m} AND m.x_3812 + {stop_snap_max_dist_m}
      AND s.sy BETWEEN m.y_3812 - {stop_snap_max_dist_m} AND m.y_3812 + {stop_snap_max_dist_m} AND ST_DWithin(s.pt_3812, m.pt_0d_3812, {stop_snap_max_dist_m})
    QUALIFY row_number() OVER (PARTITION BY s.entity_id ORDER BY ST_Distance(s.pt_3812, m.pt_0d_3812) ASC, m.h3_res12 ASC, m.segment_id ASC) = 1
)
SELECT s.entity_id, s.has_name, s.primary_cat, s.secondary_cat,
    ('stop_' || LOWER(REGEXP_REPLACE(s.primary_cat, '[^a-zA-Z0-9]+', '_', 'g')) || '__' || LOWER(s.secondary_cat))::VARCHAR AS tuple_slug,
    s.name_fr, s.name_nl, c.street_fr, c.street_nl, c.segment_id, c.magnet_id,
    CASE WHEN c.magnet_id IS NOT NULL THEN [c.magnet_id] ELSE []::VARCHAR[] END AS magnet_ids,
    c.h3_res12, c.h3_res11, COALESCE(c.h3_res9, s.h3_r9) AS h3_res9, c.dist_m
FROM raw_stops s LEFT JOIN stop_cands c ON s.entity_id = c.entity_id;

CREATE OR REPLACE TEMP TABLE tmp_master_lu AS
WITH grouped AS (
    SELECT {lu_id_expr}::VARCHAR AS entity_id, BOOL_OR(COALESCE(has_name, FALSE)) AS has_name,
        COALESCE(NULLIF(TRIM(FIRST(CAST(misc.subtype AS VARCHAR) ORDER BY h3_cell ASC)), ''), 'unclassified') AS raw_sub,
        COALESCE(NULLIF(TRIM(FIRST(CAST(misc.class AS VARCHAR) ORDER BY h3_cell ASC)), ''), 'unclassified') AS raw_cls,
        FIRST({lu_name_fr_expr} ORDER BY h3_cell ASC) AS name_fr, FIRST({lu_name_nl_expr} ORDER BY h3_cell ASC) AS name_nl,
        MIN(h3_cell) AS h3_r9, list_distinct(flatten(list(COALESCE(h3_res9, [h3_cell])))) AS cells_r9,
        ST_Multi(ST_Union_Agg(geometry))::GEOMETRY('EPSG:3812') AS geometry
    FROM {flt_lu_expr} WHERE {lu_enabled_sql} AND geometry IS NOT NULL AND {halo_r8_filter}
      AND COALESCE(CAST(misc.subtype AS VARCHAR), '') NOT IN ('residential', 'developed', 'horticulture') GROUP BY 1
)
SELECT entity_id, has_name,
    CASE WHEN NOT has_name AND (raw_sub IN ('park', 'recreation', 'garden', 'nature_reserve', 'protected') OR raw_cls IN ('park', 'recreation', 'garden', 'nature_reserve')) THEN 'green_space_unnamed' ELSE raw_sub END AS primary_cat,
    raw_cls AS secondary_cat, name_fr, name_nl, h3_r9, cells_r9, geometry,
    ST_Boundary(ST_SimplifyPreserveTopology(geometry, {lu_boundary_simplify_tol_m})) AS boundary_geom, ST_Area(geometry) AS area_m2,
    ST_X(ST_Centroid(geometry)) AS cx, ST_Y(ST_Centroid(geometry)) AS cy,
    ST_XMin(geometry) AS xmin, ST_XMax(geometry) AS xmax, ST_YMin(geometry) AS ymin, ST_YMax(geometry) AS ymax
FROM grouped WHERE {owner_lu_r8_filter} AND (has_name OR ST_Area(geometry) >= {min_unnamed_green_area_m2} OR (raw_sub NOT IN ('park', 'recreation', 'garden', 'nature_reserve', 'protected') AND raw_cls NOT IN ('park', 'recreation', 'garden', 'nature_reserve')));

CREATE OR REPLACE TEMP TABLE tmp_lu_magnet_links AS
WITH lu_cells AS (SELECT entity_id, unnest(cells_r9)::BIGINT AS cell_r9 FROM tmp_master_lu),
dedup_pairs AS (
    SELECT DISTINCT l.entity_id, m.magnet_id, m.segment_id, m.street_fr, m.street_nl, m.h3_res12, m.h3_res11, m.h3_res9, m.pt_0d_3812, m.x_3812, m.y_3812
    FROM tmp_master_lu l JOIN lu_cells lc ON l.entity_id = lc.entity_id JOIN tmp_mag_ring9 m ON lc.cell_r9 = m.ring_r9
    WHERE m.x_3812 BETWEEN l.xmin - {lu_bbox_pad_m} AND l.xmax + {lu_bbox_pad_m}
      AND m.y_3812 BETWEEN l.ymin - {lu_bbox_pad_m} AND l.ymax + {lu_bbox_pad_m}
),
raw_dists AS (
    SELECT dp.entity_id, dp.magnet_id, dp.segment_id, dp.street_fr, dp.street_nl, dp.h3_res12, dp.h3_res11, dp.h3_res9,
        ROUND(SQRT((l.cx - dp.x_3812)*(l.cx - dp.x_3812) + (l.cy - dp.y_3812)*(l.cy - dp.y_3812)), 2) AS dist_centroid_m,
        ROUND(ST_Distance(l.boundary_geom, dp.pt_0d_3812), 2) AS dist_facade_m
    FROM dedup_pairs dp JOIN tmp_master_lu l ON dp.entity_id = l.entity_id
    WHERE ST_DWithin(l.boundary_geom, dp.pt_0d_3812, {lu_snap_max_dist_m})
),
cand_dists AS (
    SELECT *, MIN(dist_facade_m) OVER (PARTITION BY entity_id) AS min_f_m FROM raw_dists
)
SELECT l.entity_id, l.has_name, l.primary_cat, l.secondary_cat,
    LOWER(REGEXP_REPLACE('lu_' || l.primary_cat || '__' || l.secondary_cat, '[^a-zA-Z0-9_]+', '_', 'g'))::VARCHAR AS tuple_slug,
    l.name_fr, l.name_nl, FIRST(c.street_fr ORDER BY c.dist_facade_m ASC NULLS LAST, c.h3_res12 ASC, c.segment_id ASC) AS street_fr, FIRST(c.street_nl ORDER BY c.dist_facade_m ASC NULLS LAST, c.h3_res12 ASC, c.segment_id ASC) AS street_nl,
    FIRST(c.segment_id ORDER BY c.dist_facade_m ASC NULLS LAST, c.h3_res12 ASC, c.segment_id ASC) AS segment_id, FIRST(c.magnet_id ORDER BY c.dist_facade_m ASC NULLS LAST, c.h3_res12 ASC, c.segment_id ASC) AS magnet_id,
    COALESCE(list_sort(list_distinct(list(c.magnet_id) FILTER (WHERE c.dist_facade_m <= {lu_active_facade_max_dist_m} OR c.dist_facade_m = c.min_f_m))), []::VARCHAR[]) AS magnet_ids,
    FIRST(c.h3_res12 ORDER BY c.dist_facade_m ASC NULLS LAST, c.h3_res12 ASC, c.segment_id ASC) AS h3_res12, FIRST(c.h3_res11 ORDER BY c.dist_facade_m ASC NULLS LAST, c.h3_res12 ASC, c.segment_id ASC) AS h3_res11,
    COALESCE(FIRST(c.h3_res9 ORDER BY c.dist_facade_m ASC NULLS LAST, c.h3_res12 ASC, c.segment_id ASC), l.h3_r9) AS h3_res9, MIN(c.dist_centroid_m)::DOUBLE AS dist_centroid_m, MIN(c.dist_facade_m)::DOUBLE AS dist_facade_m
FROM tmp_master_lu l LEFT JOIN cand_dists c ON l.entity_id = c.entity_id
GROUP BY l.entity_id, l.has_name, l.primary_cat, l.secondary_cat, l.name_fr, l.name_nl, l.h3_r9;
