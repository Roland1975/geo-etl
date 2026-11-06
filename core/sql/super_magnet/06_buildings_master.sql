-- core/sql/super_magnet/06_buildings_master.sql
-- VERSION ID: 04
-- [REG-SUPER-01] Extracts 100% unclipped 2D/3D master buildings from build_entity_store.

CREATE OR REPLACE TEMP TABLE tmp_master_buildings AS
WITH active_ids AS (
    SELECT DISTINCT {flt_bld_id_expr}::VARCHAR AS active_entity_id FROM {flt_bld_expr}
)
SELECT {ent_bld_id_expr}::VARCHAR AS entity_id, COALESCE(b.has_name, FALSE)::BOOLEAN AS has_name,
    COALESCE(NULLIF(TRIM(CAST(b.misc.subtype AS VARCHAR)), ''), 'unclassified') AS raw_subtype,
    COALESCE(NULLIF(TRIM(CAST(b.misc.class AS VARCHAR)), ''), 'unclassified') AS raw_class,
    {bld_name_fr_expr} AS name_fr,
    {bld_name_nl_expr} AS name_nl,
    {bld_height_expr} AS raw_height_m, {bld_floors_expr} AS raw_floors,
    b.h3_cell::BIGINT AS h3_r9, b.geometry::GEOMETRY('EPSG:3812') AS geometry,
    ST_Boundary(b.geometry) AS boundary_geom, ST_Centroid(b.geometry) AS centroid_3812,
    ST_Area(b.geometry)::DOUBLE AS area_2d_m2,
    ST_XMin(b.geometry) AS xmin, ST_XMax(b.geometry) AS xmax, ST_YMin(b.geometry) AS ymin, ST_YMax(b.geometry) AS ymax
FROM {ent_bld_expr} b JOIN active_ids a ON {ent_bld_id_expr}::VARCHAR = a.active_entity_id
WHERE b.geometry IS NOT NULL AND ST_IsEmpty(b.geometry) = FALSE
QUALIFY row_number() OVER (PARTITION BY {ent_bld_id_expr} ORDER BY ST_Area(b.geometry) DESC) = 1;

CREATE OR REPLACE TEMP TABLE tmp_bld_magnet_dists AS
SELECT b.entity_id, m.magnet_id, m.segment_id, m.h3_res12, m.h3_res11, m.h3_res9,
    m.street_fr, m.street_nl, m.street_norm_fr, m.street_norm_nl,
    ROUND(ST_Distance(b.centroid_3812, m.pt_0d_3812), 2)::DOUBLE AS dist_centroid_m,
    ROUND(ST_Distance(b.boundary_geom, m.pt_0d_3812), 2)::DOUBLE AS dist_facade_m
FROM tmp_master_buildings b JOIN tmp_mag_ring9 m ON b.h3_r9 = m.ring_r9
WHERE m.x_3812 >= b.xmin - {bld_ring_bbox_pad_m} AND m.x_3812 <= b.xmax + {bld_ring_bbox_pad_m}
  AND m.y_3812 >= b.ymin - {bld_ring_bbox_pad_m} AND m.y_3812 <= b.ymax + {bld_ring_bbox_pad_m}
  AND ST_DWithin(b.boundary_geom, m.pt_0d_3812, {bld_fallback_max_dist_m});
