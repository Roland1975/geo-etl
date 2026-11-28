-- core/sql/snap_facade_entities_res12/02_buildings_addresses_pois_links.sql
-- [REG-SUPER-01] & [GLOBAL-ARC-51] Worker-scoped master buildings, BOSA door reconciliation (via_facade + direct_pt) & 3-source active building links.

CREATE OR REPLACE TEMP TABLE tmp_master_buildings AS
WITH active_ids AS (SELECT DISTINCT {flt_bld_id_expr}::VARCHAR AS active_entity_id FROM {flt_bld_expr} WHERE {bld_enabled_sql} AND {halo_r8_filter}),
raw_b AS (
    SELECT {ent_bld_id_expr}::VARCHAR AS entity_id, COALESCE(b.has_name, FALSE)::BOOLEAN AS has_name, COALESCE(NULLIF(TRIM(CAST(b.misc.subtype AS VARCHAR)), ''), 'unclassified') AS raw_subtype, COALESCE(NULLIF(TRIM(CAST(b.misc.class AS VARCHAR)), ''), 'unclassified') AS raw_class,
        {bld_name_fr_expr} AS name_fr, {bld_name_nl_expr} AS name_nl, {bld_height_expr} AS raw_height_m, {bld_floors_expr} AS raw_floors, b.h3_cell::BIGINT AS h3_r9, ({bld_owner_r8_filter})::BOOLEAN AS is_owner_r8, b.geometry::GEOMETRY('{metric_crs}') AS geometry,
        ST_Boundary(ST_SimplifyPreserveTopology(b.geometry, {bld_boundary_simplify_tol_m})) AS boundary_geom, ST_Centroid(b.geometry) AS centroid_3812, ST_Area(b.geometry)::DOUBLE AS area_2d_m2,
        ST_XMin(b.geometry) AS xmin, ST_XMax(b.geometry) AS xmax, ST_YMin(b.geometry) AS ymin, ST_YMax(b.geometry) AS ymax
    FROM {ent_bld_expr} b JOIN active_ids a ON {ent_bld_id_expr}::VARCHAR = a.active_entity_id WHERE b.geometry IS NOT NULL AND ST_IsEmpty(b.geometry) = FALSE AND {bld_halo_r8_filter}
)
SELECT *, ST_X(centroid_3812) AS cx, ST_Y(centroid_3812) AS cy FROM raw_b QUALIFY row_number() OVER (PARTITION BY entity_id ORDER BY area_2d_m2 DESC, h3_r9 ASC) = 1;
CREATE OR REPLACE TEMP TABLE tmp_addr_bld AS
WITH raw_addr_0 AS (
    SELECT {addr_id_expr}::VARCHAR AS entity_id, COALESCE(NULLIF(UPPER(TRIM(to_json(misc)->>'country')), ''), '') AS country_iso2, CASE WHEN UPPER(TRIM(COALESCE(to_json(misc)->>'region', ''))) IN ('BE-WAL', 'WAL') OR UPPER(TRIM(COALESCE(to_json(misc)->>'country', ''))) = 'FR' THEN 'FR' WHEN UPPER(TRIM(COALESCE(to_json(misc)->>'region', ''))) IN ('BE-VLG', 'VLG') OR UPPER(TRIM(COALESCE(to_json(misc)->>'country', ''))) = 'NL' THEN 'NL' WHEN UPPER(TRIM(COALESCE(to_json(misc)->>'country', ''))) = 'DE' THEN 'DE' WHEN UPPER(TRIM(COALESCE(to_json(misc)->>'country', ''))) = 'LU' THEN 'FR_DE_LB' ELSE 'FR_NL' END AS a_lz, {addr_street_fr_expr} AS street_fr, {addr_street_nl_expr} AS street_nl, NULLIF(TRIM(CAST(misc.number AS VARCHAR)), '') AS house_number, NULLIF(TRIM(CAST(misc.unit AS VARCHAR)), '') AS unit,
        (NULLIF(TRIM(CAST(misc.unit AS VARCHAR)), '') IS NOT NULL) AS has_u, NULLIF(TRIM(REGEXP_REPLACE(COALESCE(CAST(misc.postcode AS VARCHAR), ''), '{postcode_clean_re}', '')), '') AS raw_pc, h3_cell::BIGINT AS h3_r9, ST_Centroid(geometry) AS pt_3812
    FROM {flt_addr_expr} WHERE {addr_enabled_sql} AND geometry IS NOT NULL AND {owner_r8_filter}
), raw_addr AS (SELECT *, norm_lex_by_lang(street_fr, a_lz) AS a_norm_fr, norm_lex_by_lang(street_nl, a_lz) AS a_norm_nl, CASE WHEN regexp_matches(COALESCE(raw_pc, ''), '^[0-9]{4}[[:space:]]?[A-Za-z]{2}$') THEN UPPER(LEFT(raw_pc, 4) || ' ' || RIGHT(raw_pc, 2)) ELSE raw_pc END AS postcode, ST_X(pt_3812) AS ax, ST_Y(pt_3812) AS ay FROM raw_addr_0),
u_pts AS (SELECT ax, ay, has_u, FIRST(pt_3812) AS pt_3812, CAST(FLOOR(ax / 250.0) AS BIGINT) AS gx FROM raw_addr GROUP BY 1, 2, 3),
b_grid AS (SELECT entity_id, geometry, xmin, xmax, ymin, ymax, unnest(range(CAST(FLOOR((xmin - {addr_via_bld_max_dist_m}) / 250.0) AS BIGINT), CAST(FLOOR((xmax + {addr_via_bld_max_dist_m}) / 250.0) AS BIGINT) + 1)) AS gx FROM tmp_master_buildings),
pt_bld AS (
    SELECT u.ax, u.ay, u.has_u, b.entity_id AS building_id, ROUND(ST_Distance(u.pt_3812, b.geometry), 2) AS addr_to_bld_m
    FROM u_pts u JOIN b_grid b ON u.gx = b.gx WHERE u.ax >= b.xmin - {addr_via_bld_max_dist_m} AND u.ax <= b.xmax + {addr_via_bld_max_dist_m} AND u.ay >= b.ymin - {addr_via_bld_max_dist_m} AND u.ay <= b.ymax + {addr_via_bld_max_dist_m} AND ST_DWithin(u.pt_3812, b.geometry, CASE WHEN u.has_u THEN {addr_via_bld_max_dist_m} ELSE {addr_to_bld_max_dist_m} END)
    QUALIFY row_number() OVER (PARTITION BY u.ax, u.ay, u.has_u ORDER BY (ST_Distance(u.pt_3812, b.geometry) <= {addr_to_bld_max_dist_m}) DESC, ST_Distance(u.pt_3812, b.geometry) ASC, b.entity_id ASC) = 1
)
SELECT a.*, pb.building_id, pb.addr_to_bld_m FROM raw_addr a LEFT JOIN pt_bld pb ON a.ax = pb.ax AND a.ay = pb.ay AND a.has_u = pb.has_u;
CREATE OR REPLACE TEMP TABLE tmp_bld_magnet_dists AS
WITH addr_blds AS (SELECT DISTINCT building_id, TRUE AS has_addr FROM tmp_addr_bld WHERE building_id IS NOT NULL),
b_scope AS (SELECT b.*, CASE WHEN ab.has_addr THEN {bld_bbox_pad_m} ELSE {bld_snap_max_dist_m} END AS eff_pad_m FROM tmp_master_buildings b LEFT JOIN addr_blds ab ON b.entity_id = ab.building_id WHERE b.is_owner_r8 OR ab.has_addr)
SELECT b.entity_id, b.is_owner_r8, m.magnet_id, m.segment_id, m.h3_res12, m.h3_res11, m.h3_res9, m.street_fr, m.street_nl, m.street_norm_fr, m.street_norm_nl, m.all_norms_fr, m.all_norms_nl, ST_ClosestPoint(b.boundary_geom, m.pt_0d_3812) AS facade_pt_3812,
    ROUND(SQRT((b.cx - m.x_3812)*(b.cx - m.x_3812) + (b.cy - m.y_3812)*(b.cy - m.y_3812)), 2)::DOUBLE AS dist_centroid_m, ROUND(ST_Distance(b.boundary_geom, m.pt_0d_3812), 2)::DOUBLE AS dist_facade_m
FROM b_scope b JOIN tmp_mag_ring9 m ON b.h3_r9 = m.ring_r9 WHERE m.x_3812 >= b.xmin - b.eff_pad_m AND m.x_3812 <= b.xmax + b.eff_pad_m AND m.y_3812 >= b.ymin - b.eff_pad_m AND m.y_3812 <= b.ymax + b.eff_pad_m AND ST_DWithin(b.boundary_geom, m.pt_0d_3812, b.eff_pad_m);
CREATE OR REPLACE TEMP TABLE tmp_addr_magnet_links AS
WITH via_facade AS (
    SELECT ab.entity_id AS addr_id, bm.magnet_id, bm.h3_res12, bm.h3_res11, bm.h3_res9, bm.segment_id, bm.dist_centroid_m AS bld_cent_dist_m, bm.dist_facade_m AS bld_facade_dist_m,
        ((ab.a_norm_fr != '' AND (list_contains(bm.all_norms_fr, ab.a_norm_fr) OR list_contains(bm.all_norms_nl, ab.a_norm_fr))) OR (ab.a_norm_nl != '' AND (list_contains(bm.all_norms_nl, ab.a_norm_nl) OR list_contains(bm.all_norms_fr, ab.a_norm_nl)))) AS is_same_st
    FROM tmp_addr_bld ab JOIN tmp_bld_magnet_dists bm ON ab.building_id = bm.entity_id
    WHERE bm.dist_facade_m <= {addr_via_bld_max_dist_m} OR (bm.dist_facade_m <= {addr_snap_max_dist_m} AND ((ab.a_norm_fr != '' AND (list_contains(bm.all_norms_fr, ab.a_norm_fr) OR list_contains(bm.all_norms_nl, ab.a_norm_fr))) OR (ab.a_norm_nl != '' AND (list_contains(bm.all_norms_nl, ab.a_norm_nl) OR list_contains(bm.all_norms_fr, ab.a_norm_nl)))))
    QUALIFY row_number() OVER (PARTITION BY ab.entity_id ORDER BY is_same_st DESC, bm.dist_facade_m ASC, ST_Distance(ab.pt_3812, bm.facade_pt_3812) ASC, bm.h3_res12 ASC, bm.segment_id ASC) = 1
), orphan_addr AS (SELECT ab.* FROM tmp_addr_bld ab LEFT JOIN via_facade vf ON ab.entity_id = vf.addr_id WHERE vf.magnet_id IS NULL),
direct_pt AS (
    SELECT oa.entity_id AS addr_id, m.magnet_id, m.h3_res12, m.h3_res11, m.h3_res9, m.segment_id, ROUND(ST_Distance(oa.pt_3812, m.pt_0d_3812), 2) AS direct_dist_m,
        ((oa.a_norm_fr != '' AND (list_contains(m.all_norms_fr, oa.a_norm_fr) OR list_contains(m.all_norms_nl, oa.a_norm_fr))) OR (oa.a_norm_nl != '' AND (list_contains(m.all_norms_nl, oa.a_norm_nl) OR list_contains(m.all_norms_fr, oa.a_norm_nl)))) AS is_same_st
    FROM orphan_addr oa JOIN tmp_mag_ring9 m ON oa.h3_r9 = m.ring_r9
    WHERE oa.ax BETWEEN m.x_3812 - {addr_snap_max_dist_m} AND m.x_3812 + {addr_snap_max_dist_m} AND oa.ay BETWEEN m.y_3812 - {addr_snap_max_dist_m} AND m.y_3812 + {addr_snap_max_dist_m} AND ST_DWithin(oa.pt_3812, m.pt_0d_3812, {addr_snap_max_dist_m})
    QUALIFY row_number() OVER (PARTITION BY oa.entity_id ORDER BY is_same_st DESC, direct_dist_m ASC, m.h3_res12 ASC, m.segment_id ASC) = 1
)
SELECT ab.entity_id, ab.country_iso2, ab.street_fr, ab.street_nl, ab.house_number, ab.unit, ab.postcode, ab.h3_r9, ab.building_id,
    COALESCE(vf.magnet_id, dp.magnet_id) AS magnet_id, COALESCE(vf.segment_id, dp.segment_id) AS segment_id, COALESCE(vf.h3_res12, dp.h3_res12) AS h3_res12, COALESCE(vf.h3_res11, dp.h3_res11) AS h3_res11, COALESCE(vf.h3_res9, dp.h3_res9) AS h3_res9,
    COALESCE(dp.direct_dist_m, vf.bld_cent_dist_m)::DOUBLE AS dist_centroid_m, COALESCE(vf.bld_facade_dist_m, dp.direct_dist_m)::DOUBLE AS dist_facade_m
FROM tmp_addr_bld ab LEFT JOIN via_facade vf ON ab.entity_id = vf.addr_id LEFT JOIN direct_pt dp ON ab.entity_id = dp.addr_id;
CREATE OR REPLACE TEMP TABLE tmp_poi_magnet_links AS
WITH raw_pois_0 AS (
    SELECT {poi_id_expr}::VARCHAR AS entity_id, COALESCE(has_name, TRUE)::BOOLEAN AS has_name,
        COALESCE(NULLIF(TRIM(CAST(misc.basic_category AS VARCHAR)), ''), 'unclassified') AS primary_cat, COALESCE(NULLIF(TRIM(CAST(misc.category AS VARCHAR)), ''), 'unclassified') AS secondary_cat,
        {poi_name_fr_expr} AS name_fr, {poi_name_nl_expr} AS name_nl, {poi_brand_expr} AS brand_name, {poi_street_fr_expr} AS raw_st_fr, {poi_street_nl_expr} AS raw_st_nl,
        norm_lex(regexp_replace(COALESCE({poi_street_fr_expr}, ''), '{house_num_strip_re}', '', 'g')) AS p_norm_fr, norm_lex(regexp_replace(COALESCE({poi_street_nl_expr}, ''), '{house_num_strip_re}', '', 'g')) AS p_norm_nl,
        NULLIF(regexp_extract(COALESCE({poi_street_fr_expr}, ''), '{house_num_extract_re}', 1), '') AS house_number, NULLIF(TRIM(REGEXP_REPLACE(COALESCE(CAST(misc.postcode AS VARCHAR), ''), '{postcode_clean_re}', '')), '') AS raw_pc,
        h3_cell::BIGINT AS h3_r9, ST_Centroid(geometry) AS pt_3812
    FROM {flt_poi_expr} WHERE {poi_enabled_sql} AND geometry IS NOT NULL AND {owner_r8_filter}
), raw_pois AS (SELECT *, CASE WHEN regexp_matches(COALESCE(raw_pc, ''), '^[0-9]{4}[[:space:]]?[A-Za-z]{2}$') THEN UPPER(LEFT(raw_pc, 4) || ' ' || RIGHT(raw_pc, 2)) ELSE raw_pc END AS postcode, ST_X(pt_3812) AS px, ST_Y(pt_3812) AS py, CAST(FLOOR(ST_X(pt_3812) / 250.0) AS BIGINT) AS gx FROM raw_pois_0),
b_grid_p AS (SELECT entity_id, geometry, xmin, xmax, ymin, ymax, unnest(range(CAST(FLOOR((xmin - {poi_to_bld_max_dist_m}) / 250.0) AS BIGINT), CAST(FLOOR((xmax + {poi_to_bld_max_dist_m}) / 250.0) AS BIGINT) + 1)) AS gx FROM tmp_master_buildings),
poi_bld AS (
    SELECT p.entity_id AS poi_id, b.entity_id AS building_id, ROUND(ST_Distance(p.pt_3812, b.geometry), 2) AS bld_dist_m
    FROM raw_pois p JOIN b_grid_p b ON p.gx = b.gx AND p.px >= b.xmin - {poi_to_bld_max_dist_m} AND p.px <= b.xmax + {poi_to_bld_max_dist_m} AND p.py >= b.ymin - {poi_to_bld_max_dist_m} AND p.py <= b.ymax + {poi_to_bld_max_dist_m} AND ST_DWithin(p.pt_3812, b.geometry, {poi_to_bld_max_dist_m})
    QUALIFY row_number() OVER (PARTITION BY p.entity_id ORDER BY ST_Distance(p.pt_3812, b.geometry) ASC, b.entity_id ASC) = 1
), poi_mag AS (
    SELECT p.entity_id AS poi_id, m.street_fr, m.street_nl, m.segment_id, m.magnet_id, m.h3_res12, m.h3_res11, m.h3_res9, ROUND(ST_Distance(p.pt_3812, m.pt_0d_3812), 2)::DOUBLE AS mag_dist_m
    FROM raw_pois p JOIN tmp_mag_ring9 m ON p.h3_r9 = m.ring_r9
    WHERE p.px BETWEEN m.x_3812 - {poi_snap_max_dist_m} AND m.x_3812 + {poi_snap_max_dist_m} AND p.py BETWEEN m.y_3812 - {poi_snap_max_dist_m} AND m.y_3812 + {poi_snap_max_dist_m} AND ST_DWithin(p.pt_3812, m.pt_0d_3812, {poi_snap_max_dist_m})
    QUALIFY row_number() OVER (PARTITION BY p.entity_id ORDER BY CASE WHEN (p.p_norm_fr != '' AND (list_contains(m.all_norms_fr, p.p_norm_fr) OR list_contains(m.all_norms_nl, p.p_norm_fr))) OR (p.p_norm_nl != '' AND (list_contains(m.all_norms_nl, p.p_norm_nl) OR list_contains(m.all_norms_fr, p.p_norm_nl))) THEN 0 ELSE 1 END ASC, ST_Distance(p.pt_3812, m.pt_0d_3812) ASC, m.h3_res12 ASC, m.segment_id ASC) = 1
)
SELECT p.entity_id, p.has_name, p.primary_cat, p.secondary_cat, p.brand_name, LOWER(REGEXP_REPLACE('poi_' || p.primary_cat || '__' || p.secondary_cat, '[^a-zA-Z0-9_]+', '_', 'g'))::VARCHAR AS tuple_slug,
    p.name_fr, p.name_nl, COALESCE(p.raw_st_fr, m.street_fr) AS street_fr, COALESCE(p.raw_st_nl, m.street_nl) AS street_nl, p.house_number, p.postcode, pb.building_id, m.segment_id, m.magnet_id, m.h3_res12, m.h3_res11, COALESCE(m.h3_res9, p.h3_r9) AS h3_res9,
    m.mag_dist_m AS dist_centroid_m, COALESCE(pb.bld_dist_m, m.mag_dist_m)::DOUBLE AS dist_facade_m
FROM raw_pois p LEFT JOIN poi_bld pb ON p.entity_id = pb.poi_id LEFT JOIN poi_mag m ON p.entity_id = m.poi_id;
CREATE OR REPLACE TEMP TABLE tmp_link_bld_active AS
SELECT building_id AS entity_id, magnet_id, h3_res12, h3_res11, h3_res9, segment_id, street_fr, street_nl, dist_centroid_m, dist_facade_m, 'OFFICIAL_BOSA_DOOR'::VARCHAR AS link_source FROM tmp_addr_magnet_links WHERE building_id IS NOT NULL AND magnet_id IS NOT NULL
UNION ALL SELECT entity_id, magnet_id, h3_res12, h3_res11, h3_res9, segment_id, street_fr, street_nl, dist_centroid_m, dist_facade_m, 'FACADE_FOOTPRINT'::VARCHAR AS link_source FROM tmp_bld_magnet_dists WHERE is_owner_r8 AND dist_facade_m <= {bld_active_facade_max_dist_m}
UNION ALL SELECT building_id AS entity_id, magnet_id, h3_res12, h3_res11, h3_res9, segment_id, street_fr, street_nl, dist_centroid_m, dist_facade_m, 'POI_HOST'::VARCHAR AS link_source FROM tmp_poi_magnet_links WHERE building_id IS NOT NULL AND magnet_id IS NOT NULL;
CREATE OR REPLACE TEMP TABLE tmp_bld_links_agg AS
WITH fb AS (
    SELECT entity_id, FIRST(magnet_id ORDER BY dist_facade_m ASC, h3_res12 ASC, segment_id ASC) AS fb_mag_id, FIRST(segment_id ORDER BY dist_facade_m ASC, h3_res12 ASC, segment_id ASC) AS fb_seg_id, FIRST(h3_res12 ORDER BY dist_facade_m ASC, h3_res12 ASC, segment_id ASC) AS fb_r12, FIRST(h3_res11 ORDER BY dist_facade_m ASC, h3_res12 ASC, segment_id ASC) AS fb_r11, FIRST(h3_res9 ORDER BY dist_facade_m ASC, h3_res12 ASC, segment_id ASC) AS fb_r9,
        FIRST(street_fr ORDER BY dist_facade_m ASC, h3_res12 ASC, segment_id ASC) AS fb_fr, FIRST(street_nl ORDER BY dist_facade_m ASC, h3_res12 ASC, segment_id ASC) AS fb_nl, MIN(dist_centroid_m) AS fb_cent_m, MIN(dist_facade_m) AS fb_fac_m
    FROM tmp_bld_magnet_dists WHERE is_owner_r8 AND dist_facade_m <= {bld_snap_max_dist_m} GROUP BY 1
), act_rk AS (SELECT *, CASE link_source WHEN 'OFFICIAL_BOSA_DOOR' THEN 0 WHEN 'FACADE_FOOTPRINT' THEN 1 ELSE 2 END AS src_prio, COUNT(*) FILTER (WHERE link_source = 'OFFICIAL_BOSA_DOOR') OVER (PARTITION BY entity_id, magnet_id) AS mag_doors FROM tmp_link_bld_active),
act AS (
    SELECT entity_id, FIRST(magnet_id ORDER BY src_prio ASC, mag_doors DESC, dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) AS act_mag_id, FIRST(segment_id ORDER BY src_prio ASC, mag_doors DESC, dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) AS act_seg_id,
        FIRST(h3_res12 ORDER BY src_prio ASC, mag_doors DESC, dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) AS act_r12, FIRST(h3_res11 ORDER BY src_prio ASC, mag_doors DESC, dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) AS act_r11, FIRST(h3_res9 ORDER BY src_prio ASC, mag_doors DESC, dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) AS act_r9,
        list_sort(list_distinct(list(magnet_id))) AS act_mag_ids, FIRST(street_fr ORDER BY src_prio ASC, mag_doors DESC, dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) FILTER (WHERE street_fr IS NOT NULL) AS act_fr, FIRST(street_nl ORDER BY src_prio ASC, mag_doors DESC, dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) FILTER (WHERE street_nl IS NOT NULL) AS act_nl,
        MIN(dist_centroid_m) AS act_cent_m, MIN(dist_facade_m) AS act_fac_m, MIN(src_prio)::SMALLINT AS best_src_prio, COUNT(*) FILTER (WHERE src_prio = 0)::INTEGER AS n_door_links
    FROM act_rk GROUP BY 1
)
SELECT COALESCE(a.entity_id, f.entity_id) AS entity_id, COALESCE(a.act_seg_id, f.fb_seg_id) AS segment_id, COALESCE(a.act_mag_id, f.fb_mag_id) AS magnet_id,
    COALESCE(a.act_mag_ids, CASE WHEN f.fb_mag_id IS NOT NULL THEN [f.fb_mag_id] ELSE []::VARCHAR[] END) AS magnet_ids, COALESCE(a.act_r12, f.fb_r12) AS h3_res12, COALESCE(a.act_r11, f.fb_r11) AS h3_res11, COALESCE(a.act_r9, f.fb_r9) AS h3_res9,
    COALESCE(a.act_fr, f.fb_fr) AS street_fr, COALESCE(a.act_nl, f.fb_nl) AS street_nl, COALESCE(a.act_cent_m, f.fb_cent_m)::DOUBLE AS dist_centroid_m, COALESCE(a.act_fac_m, f.fb_fac_m)::DOUBLE AS dist_facade_m,
    COALESCE(a.best_src_prio, 3)::SMALLINT AS best_src_prio, COALESCE(a.n_door_links, 0)::INTEGER AS n_door_links
FROM act a FULL OUTER JOIN fb f ON a.entity_id = f.entity_id;
DROP TABLE IF EXISTS tmp_addr_bld; DROP TABLE IF EXISTS tmp_bld_magnet_dists; DROP TABLE IF EXISTS tmp_mag_ring9;
