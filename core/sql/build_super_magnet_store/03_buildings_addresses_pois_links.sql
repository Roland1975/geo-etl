-- core/sql/build_super_magnet_store/03_buildings_addresses_pois_links.sql
-- VERSION ID: 04
-- [REG-SUPER-01] Worker-scoped master buildings & BOSA short-circuit (via_facade -> direct_pt on orphans only).

CREATE OR REPLACE TEMP TABLE tmp_master_buildings AS
WITH active_ids AS (SELECT DISTINCT {flt_bld_id_expr}::VARCHAR AS active_entity_id FROM {flt_bld_expr} WHERE {halo_r8_filter})
SELECT {ent_bld_id_expr}::VARCHAR AS entity_id, COALESCE(b.has_name, FALSE)::BOOLEAN AS has_name,
    COALESCE(NULLIF(TRIM(CAST(b.misc.subtype AS VARCHAR)), ''), 'unclassified') AS raw_subtype,
    COALESCE(NULLIF(TRIM(CAST(b.misc.class AS VARCHAR)), ''), 'unclassified') AS raw_class,
    {bld_name_fr_expr} AS name_fr, {bld_name_nl_expr} AS name_nl, {bld_height_expr} AS raw_height_m, {bld_floors_expr} AS raw_floors,
    b.h3_cell::BIGINT AS h3_r9, ({bld_owner_r8_filter})::BOOLEAN AS is_owner_r8, b.geometry::GEOMETRY('EPSG:3812') AS geometry,
    ST_Boundary(ST_SimplifyPreserveTopology(b.geometry, {boundary_simplify_tolerance_m})) AS boundary_geom,
    ST_Centroid(b.geometry) AS centroid_3812, ST_X(ST_Centroid(b.geometry)) AS cx, ST_Y(ST_Centroid(b.geometry)) AS cy,
    ST_Area(b.geometry)::DOUBLE AS area_2d_m2,
    ST_XMin(b.geometry) AS xmin, ST_XMax(b.geometry) AS xmax, ST_YMin(b.geometry) AS ymin, ST_YMax(b.geometry) AS ymax
FROM {ent_bld_expr} b JOIN active_ids a ON {ent_bld_id_expr}::VARCHAR = a.active_entity_id
WHERE b.geometry IS NOT NULL AND ST_IsEmpty(b.geometry) = FALSE AND {bld_halo_r8_filter}
QUALIFY row_number() OVER (PARTITION BY {ent_bld_id_expr} ORDER BY ST_Area(b.geometry) DESC) = 1;

CREATE OR REPLACE TEMP TABLE tmp_bld_magnet_dists AS
SELECT b.entity_id, m.magnet_id, m.segment_id, m.h3_res12, m.h3_res11, m.h3_res9,
    m.street_fr, m.street_nl, m.street_norm_fr, m.street_norm_nl, m.all_norms_fr, m.all_norms_nl,
    ST_ClosestPoint(b.boundary_geom, m.pt_0d_3812) AS facade_pt_3812,
    ROUND(SQRT((b.cx - m.x_3812)*(b.cx - m.x_3812) + (b.cy - m.y_3812)*(b.cy - m.y_3812)), 2)::DOUBLE AS dist_centroid_m,
    ROUND(ST_Distance(b.boundary_geom, m.pt_0d_3812), 2)::DOUBLE AS dist_facade_m
FROM tmp_master_buildings b JOIN tmp_mag_ring9 m ON b.h3_r9 = m.ring_r9
WHERE b.is_owner_r8
  AND m.x_3812 >= b.xmin - {bld_ring_bbox_pad_m} AND m.x_3812 <= b.xmax + {bld_ring_bbox_pad_m}
  AND m.y_3812 >= b.ymin - {bld_ring_bbox_pad_m} AND m.y_3812 <= b.ymax + {bld_ring_bbox_pad_m}
  AND ST_DWithin(b.boundary_geom, m.pt_0d_3812, {bld_ring_bbox_pad_m});

CREATE OR REPLACE TEMP TABLE tmp_addr_magnet_links AS
WITH raw_addr AS (
    SELECT {addr_id_expr}::VARCHAR AS entity_id, {addr_street_fr_expr} AS street_fr, {addr_street_nl_expr} AS street_nl,
        norm_lex({addr_street_fr_expr}) AS a_norm_fr, norm_lex({addr_street_nl_expr}) AS a_norm_nl,
        NULLIF(TRIM(CAST(misc.number AS VARCHAR)), '') AS house_number, NULLIF(TRIM(CAST(misc.unit AS VARCHAR)), '') AS unit,
        NULLIF(REGEXP_REPLACE(COALESCE(CAST(misc.postcode AS VARCHAR), ''), '^[A-Za-z\-\s]+', ''), '') AS postcode,
        h3_cell::BIGINT AS h3_r9, ST_Centroid(geometry) AS pt_3812, ST_X(ST_Centroid(geometry)) AS ax, ST_Y(ST_Centroid(geometry)) AS ay
    FROM {flt_addr_expr} WHERE geometry IS NOT NULL AND {owner_r8_filter}
),
addr_bld AS (
    SELECT a.*, b.entity_id AS building_id, ROUND(ST_Distance(a.pt_3812, b.geometry), 2) AS addr_to_bld_m
    FROM raw_addr a LEFT JOIN tmp_master_buildings b
      ON a.ax >= b.xmin - {addr_to_bld_max_dist_m} AND a.ax <= b.xmax + {addr_to_bld_max_dist_m}
     AND a.ay >= b.ymin - {addr_to_bld_max_dist_m} AND a.ay <= b.ymax + {addr_to_bld_max_dist_m} AND ST_DWithin(a.pt_3812, b.geometry, {addr_to_bld_max_dist_m})
    QUALIFY row_number() OVER (PARTITION BY a.entity_id ORDER BY ST_Distance(a.pt_3812, b.geometry) ASC NULLS LAST, b.entity_id ASC) = 1
),
via_facade AS (
    SELECT ab.entity_id AS addr_id, bm.magnet_id, bm.h3_res12, bm.h3_res11, bm.h3_res9, bm.segment_id,
        bm.dist_centroid_m AS bld_cent_dist_m, bm.dist_facade_m AS bld_facade_dist_m,
        ((ab.a_norm_fr != '' AND (list_contains(bm.all_norms_fr, ab.a_norm_fr) OR list_contains(bm.all_norms_nl, ab.a_norm_fr)))
         OR (ab.a_norm_nl != '' AND (list_contains(bm.all_norms_nl, ab.a_norm_nl) OR list_contains(bm.all_norms_fr, ab.a_norm_nl)))) AS is_same_st
    FROM addr_bld ab JOIN tmp_bld_magnet_dists bm ON ab.building_id = bm.entity_id
    WHERE bm.dist_facade_m <= {addr_via_bld_max_dist_m} OR (bm.dist_facade_m <= {bld_ring_bbox_pad_m} AND ((ab.a_norm_fr != '' AND (list_contains(bm.all_norms_fr, ab.a_norm_fr) OR list_contains(bm.all_norms_nl, ab.a_norm_fr))) OR (ab.a_norm_nl != '' AND (list_contains(bm.all_norms_nl, ab.a_norm_nl) OR list_contains(bm.all_norms_fr, ab.a_norm_nl)))))
    QUALIFY row_number() OVER (PARTITION BY ab.entity_id ORDER BY is_same_st DESC, bm.dist_facade_m ASC, ST_Distance(ab.pt_3812, bm.facade_pt_3812) ASC) = 1
),
orphan_addr AS (
    SELECT ab.* FROM addr_bld ab LEFT JOIN via_facade vf ON ab.entity_id = vf.addr_id WHERE vf.magnet_id IS NULL
),
direct_pt AS (
    SELECT oa.entity_id AS addr_id, m.magnet_id, m.h3_res12, m.h3_res11, m.h3_res9, m.segment_id, ROUND(ST_Distance(oa.pt_3812, m.pt_0d_3812), 2) AS direct_dist_m,
        ((oa.a_norm_fr != '' AND (list_contains(m.all_norms_fr, oa.a_norm_fr) OR list_contains(m.all_norms_nl, oa.a_norm_fr)))
         OR (oa.a_norm_nl != '' AND (list_contains(m.all_norms_nl, oa.a_norm_nl) OR list_contains(m.all_norms_fr, oa.a_norm_nl)))) AS is_same_st
    FROM orphan_addr oa LEFT JOIN tmp_mag_ring9 m ON oa.h3_r9 = m.ring_r9 AND ST_DWithin(oa.pt_3812, m.pt_0d_3812, {bld_ring_bbox_pad_m})
    QUALIFY row_number() OVER (PARTITION BY oa.entity_id ORDER BY is_same_st DESC, direct_dist_m ASC NULLS LAST, m.h3_res12 ASC) = 1
)
SELECT ab.entity_id, ab.street_fr, ab.street_nl, ab.house_number, ab.unit, ab.postcode, ab.h3_r9, ab.building_id,
    COALESCE(vf.magnet_id, dp.magnet_id) AS magnet_id, COALESCE(vf.segment_id, dp.segment_id) AS segment_id,
    COALESCE(vf.h3_res12, dp.h3_res12) AS h3_res12, COALESCE(vf.h3_res11, dp.h3_res11) AS h3_res11, COALESCE(vf.h3_res9, dp.h3_res9) AS h3_res9,
    COALESCE(dp.direct_dist_m, vf.bld_cent_dist_m)::DOUBLE AS dist_centroid_m, COALESCE(vf.bld_facade_dist_m, dp.direct_dist_m)::DOUBLE AS dist_facade_m
FROM addr_bld ab LEFT JOIN via_facade vf ON ab.entity_id = vf.addr_id LEFT JOIN direct_pt dp ON ab.entity_id = dp.addr_id;
