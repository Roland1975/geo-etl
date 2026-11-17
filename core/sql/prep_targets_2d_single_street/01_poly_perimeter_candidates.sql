-- core/sql/prep_targets_2d_single_street/01_poly_perimeter_candidates.sql
-- VERSION ID: 01
-- [REG-VAL-05], [GLOBAL-ARC-10], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] H3 Res 11 road aggregation & 2D polygon perimeter qualification (zero h3_res12).

CREATE OR REPLACE TEMP TABLE tmp_road_r11 AS
WITH topo_r11 AS (
    SELECT t.h3_res11::BIGINT AS h3_res11,
        FIRST(COALESCE(NULLIF(t.street_norm_fr, ''), NULLIF(t.street_norm_nl, ''), NULLIF(LOWER(TRIM(t.street_fr)), ''), t.segment_id)
            ORDER BY t.class_prio ASC, t.dist_to_cell_center_m ASC, t.segment_id ASC)::VARCHAR AS street_key,
        FIRST(t.h3_res9 ORDER BY t.class_prio ASC, t.dist_to_cell_center_m ASC, t.segment_id ASC)::BIGINT AS topo_res9,
        FIRST(t.h3_res8 ORDER BY t.class_prio ASC, t.dist_to_cell_center_m ASC, t.segment_id ASC)::BIGINT AS topo_res8,
        ST_Union_Agg(t.geometry)::GEOMETRY('EPSG:3812') AS road_geom_r11
    FROM {road_topo_expr} t
    WHERE t.h3_res11 > 0 AND t.geometry IS NOT NULL
    GROUP BY 1
)
SELECT COALESCE(tr.h3_res11, o.origin_res11)::BIGINT AS h3_res11,
    COALESCE(tr.street_key, o.segment_id, 'street_0')::VARCHAR AS street_key,
    COALESCE(o.h3_res9, tr.topo_res9, h3_to_parent_macro(COALESCE(tr.h3_res11, o.origin_res11), 9))::BIGINT AS h3_res9,
    COALESCE(o.h3_res8, tr.topo_res8, h3_to_parent_macro(COALESCE(tr.h3_res11, o.origin_res11), 8))::BIGINT AS h3_res8,
    COALESCE(tr.road_geom_r11, ST_Point(o.x_3812, o.y_3812)::GEOMETRY('EPSG:3812')) AS road_geom_r11,
    COALESCE(o.x_3812, ST_X(ST_Centroid(tr.road_geom_r11)))::DOUBLE AS x_3812,
    COALESCE(o.y_3812, ST_Y(ST_Centroid(tr.road_geom_r11)))::DOUBLE AS y_3812,
    COALESCE(o.lon, ST_X(ST_Transform(ST_Centroid(tr.road_geom_r11), 'EPSG:3812', 'OGC:CRS84', true)))::DOUBLE AS lon,
    COALESCE(o.lat, ST_Y(ST_Transform(ST_Centroid(tr.road_geom_r11), 'EPSG:3812', 'OGC:CRS84', true)))::DOUBLE AS lat
FROM topo_r11 tr
FULL OUTER JOIN {origins_res11_expr} o ON tr.h3_res11 = o.origin_res11
WHERE COALESCE(tr.h3_res11, o.origin_res11, 0) > 0;

CREATE OR REPLACE TEMP TABLE tmp_poly_raw_r11_links AS
WITH fac_links AS (
    SELECT p.entity_id, r.h3_res11, r.street_key, r.h3_res9, r.h3_res8, r.road_geom_r11,
        r.x_3812, r.y_3812, r.lon, r.lat,
        CASE WHEN ST_Within(r.road_geom_r11, p.poly_geom) THEN 0.0
             ELSE ROUND(ST_Distance(p.bnd_geom, r.road_geom_r11), 2) END::DOUBLE AS dist_to_bnd_m
    FROM tmp_2d_master_polys p
    JOIN tmp_road_r11 r
      ON r.x_3812 BETWEEN p.xmin - {facade_max_dist_m} AND p.xmax + {facade_max_dist_m}
     AND r.y_3812 BETWEEN p.ymin - {facade_max_dist_m} AND p.ymax + {facade_max_dist_m}
     AND (ST_DWithin(p.bnd_geom, r.road_geom_r11, {facade_max_dist_m}) OR ST_Within(r.road_geom_r11, p.poly_geom))
),
courtyard_fb AS (
    SELECT p.entity_id, r.h3_res11, r.street_key, r.h3_res9, r.h3_res8, r.road_geom_r11,
        r.x_3812, r.y_3812, r.lon, r.lat,
        ROUND(ST_Distance(p.bnd_geom, r.road_geom_r11), 2)::DOUBLE AS dist_to_bnd_m
    FROM tmp_2d_master_polys p
    JOIN tmp_road_r11 r
      ON r.x_3812 BETWEEN p.xmin - {courtyard_fallback_max_dist_m} AND p.xmax + {courtyard_fallback_max_dist_m}
     AND r.y_3812 BETWEEN p.ymin - {courtyard_fallback_max_dist_m} AND p.ymax + {courtyard_fallback_max_dist_m}
     AND ST_DWithin(p.bnd_geom, r.road_geom_r11, {courtyard_fallback_max_dist_m})
    WHERE p.entity_id NOT IN (SELECT DISTINCT entity_id FROM fac_links)
    QUALIFY row_number() OVER (PARTITION BY p.entity_id ORDER BY dist_to_bnd_m ASC, r.h3_res11 ASC) = 1
)
SELECT * FROM fac_links
UNION ALL
SELECT * FROM courtyard_fb;

CREATE OR REPLACE TEMP TABLE tmp_poly_bosa_doors AS
WITH poly_addrs AS (
    SELECT p.entity_id, a.addr_id, a.pt_3812
    FROM tmp_2d_master_polys p
    JOIN tmp_2d_addresses a
      ON a.ax BETWEEN p.xmin - {bosa_door_max_dist_m} AND p.xmax + {bosa_door_max_dist_m}
     AND a.ay BETWEEN p.ymin - {bosa_door_max_dist_m} AND p.ymax + {bosa_door_max_dist_m}
     AND ST_DWithin(p.poly_geom, a.pt_3812, {bosa_door_max_dist_m})
),
matched_r11 AS (
    SELECT pa.entity_id, l.h3_res11,
        row_number() OVER (PARTITION BY pa.entity_id, pa.addr_id ORDER BY ST_Distance(l.road_geom_r11, pa.pt_3812) ASC, l.h3_res11 ASC) AS rk
    FROM poly_addrs pa
    JOIN tmp_poly_raw_r11_links l ON pa.entity_id = l.entity_id
    WHERE ST_DWithin(l.road_geom_r11, pa.pt_3812, 35.0)
)
SELECT DISTINCT entity_id, h3_res11, TRUE AS has_true_bosa_door
FROM matched_r11 WHERE rk = 1;

CREATE OR REPLACE TEMP TABLE tmp_poly_path_crossings AS
WITH poly_segs AS (
    SELECT p.entity_id, s.seg_id, s.geometry AS seg_geom
    FROM tmp_2d_master_polys p
    JOIN tmp_2d_segments s
      ON s.xmin <= p.xmax + {path_crossing_max_dist_m} AND s.xmax >= p.xmin - {path_crossing_max_dist_m}
     AND s.ymin <= p.ymax + {path_crossing_max_dist_m} AND s.ymax >= p.ymin - {path_crossing_max_dist_m}
     AND ST_DWithin(p.bnd_geom, s.geometry, {path_crossing_max_dist_m})
),
seg_r11 AS (
    SELECT ps.entity_id, l.h3_res11,
        row_number() OVER (PARTITION BY ps.entity_id, ps.seg_id ORDER BY ST_Distance(l.road_geom_r11, ps.seg_geom) ASC, l.h3_res11 ASC) AS rk
    FROM poly_segs ps
    JOIN tmp_poly_raw_r11_links l ON ps.entity_id = l.entity_id
    WHERE ST_DWithin(l.road_geom_r11, ps.seg_geom, 35.0)
)
SELECT DISTINCT entity_id, h3_res11, TRUE AS has_path_crossing FROM seg_r11 WHERE rk = 1
UNION
SELECT DISTINCT entity_id, h3_res11, TRUE AS has_path_crossing
FROM tmp_poly_raw_r11_links WHERE dist_to_bnd_m <= {path_crossing_max_dist_m};
