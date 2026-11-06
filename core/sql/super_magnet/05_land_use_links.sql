-- core/sql/super_magnet/05_land_use_links.sql
-- VERSION ID: 02
-- [REG-SUPER-01] Reconstitutes master land_use polygons and computes 1-M boundary facade magnet links.

CREATE OR REPLACE TEMP TABLE tmp_master_lu AS
WITH grouped AS (
    SELECT {lu_id_expr}::VARCHAR AS entity_id, BOOL_OR(COALESCE(has_name, FALSE)) AS has_name,
        COALESCE(NULLIF(TRIM(FIRST(CAST(misc.subtype AS VARCHAR))), ''), 'unclassified') AS raw_sub,
        COALESCE(NULLIF(TRIM(FIRST(CAST(misc.class AS VARCHAR))), ''), 'unclassified') AS raw_cls,
        FIRST({lu_name_fr_expr}) AS name_fr,
        FIRST({lu_name_nl_expr}) AS name_nl,
        FIRST(h3_cell) AS h3_r9, list_distinct(flatten(list(COALESCE(h3_res9, [h3_cell])))) AS cells_r9,
        ST_Multi(ST_Union_Agg(geometry))::GEOMETRY('EPSG:3812') AS geometry
    FROM {flt_lu_expr} WHERE geometry IS NOT NULL GROUP BY 1
)
SELECT entity_id, has_name,
    CASE WHEN NOT has_name AND (raw_sub IN ('park', 'recreation', 'garden', 'nature_reserve', 'protected') OR raw_cls IN ('park', 'recreation', 'garden', 'nature_reserve')) THEN 'green_space' ELSE raw_sub END AS primary_cat,
    CASE WHEN NOT has_name AND (raw_sub IN ('park', 'recreation', 'garden', 'nature_reserve', 'protected') OR raw_cls IN ('park', 'recreation', 'garden', 'nature_reserve')) THEN 'unnamed' ELSE raw_cls END AS secondary_cat,
    name_fr, name_nl, h3_r9, cells_r9, geometry, ST_Boundary(geometry) AS boundary_geom, ST_Area(geometry) AS area_m2
FROM grouped WHERE has_name OR ST_Area(geometry) >= {min_unnamed_green_area_m2} OR raw_sub NOT IN ('park', 'recreation', 'garden', 'nature_reserve', 'protected');

CREATE OR REPLACE TEMP TABLE tmp_lu_magnet_links AS
WITH lu_cells AS (SELECT entity_id, unnest(cells_r9)::BIGINT AS cell_r9 FROM tmp_master_lu),
cand_dists AS (
    SELECT l.entity_id, m.magnet_id, m.segment_id, m.street_fr, m.street_nl, m.h3_res12, m.h3_res11, m.h3_res9,
        ROUND(ST_Distance(ST_Centroid(l.geometry), m.pt_0d_3812), 2) AS dist_centroid_m,
        ROUND(ST_Distance(l.boundary_geom, m.pt_0d_3812), 2) AS dist_facade_m,
        MIN(ROUND(ST_Distance(l.boundary_geom, m.pt_0d_3812), 2)) OVER (PARTITION BY l.entity_id) AS min_f_m
    FROM tmp_master_lu l JOIN lu_cells lc ON l.entity_id = lc.entity_id JOIN tmp_mag_ring9 m ON lc.cell_r9 = m.ring_r9
    WHERE ST_DWithin(l.boundary_geom, m.pt_0d_3812, {lu_snap_max_dist_m})
)
SELECT l.entity_id, l.has_name, l.primary_cat, l.secondary_cat, ('lu_' || LOWER(l.primary_cat) || '__' || LOWER(l.secondary_cat))::VARCHAR AS tuple_slug,
    l.name_fr, l.name_nl, FIRST(c.street_fr ORDER BY c.dist_facade_m ASC) AS street_fr, FIRST(c.street_nl ORDER BY c.dist_facade_m ASC) AS street_nl,
    FIRST(c.segment_id ORDER BY c.dist_facade_m ASC) AS segment_id, FIRST(c.magnet_id ORDER BY c.dist_facade_m ASC) AS magnet_id,
    COALESCE(list_distinct(list(c.magnet_id ORDER BY c.dist_facade_m ASC) FILTER (WHERE c.dist_facade_m <= {lu_active_facade_max_dist_m} OR c.dist_facade_m = c.min_f_m)), []::VARCHAR[]) AS magnet_ids,
    FIRST(c.h3_res12 ORDER BY c.dist_facade_m ASC) AS h3_res12, FIRST(c.h3_res11 ORDER BY c.dist_facade_m ASC) AS h3_res11,
    COALESCE(FIRST(c.h3_res9 ORDER BY c.dist_facade_m ASC), l.h3_r9) AS h3_res9, MIN(c.dist_centroid_m)::DOUBLE AS dist_centroid_m, MIN(c.dist_facade_m)::DOUBLE AS dist_facade_m
FROM tmp_master_lu l LEFT JOIN cand_dists c ON l.entity_id = c.entity_id
GROUP BY l.entity_id, l.has_name, l.primary_cat, l.secondary_cat, l.name_fr, l.name_nl, l.h3_r9;
