-- core/sql/build_super_magnet_store/04_pois_and_active_bld_links.sql
-- VERSION ID: 03
-- [REG-SUPER-01] Snaps POIs (with crossroads lexical matching), unites 3 building link sources, and enriches 3D BOSA cascade.

CREATE OR REPLACE TEMP TABLE tmp_poi_magnet_links AS
WITH raw_pois AS (
    SELECT {poi_id_expr}::VARCHAR AS entity_id, COALESCE(has_name, TRUE)::BOOLEAN AS has_name,
        COALESCE(NULLIF(TRIM(CAST(misc.basic_category AS VARCHAR)), ''), 'unclassified') AS primary_cat,
        COALESCE(NULLIF(TRIM(CAST(misc.category AS VARCHAR)), ''), 'unclassified') AS secondary_cat,
        {poi_name_fr_expr} AS name_fr, {poi_name_nl_expr} AS name_nl, {poi_brand_expr} AS brand_name,
        {poi_street_fr_expr} AS raw_st_fr, {poi_street_nl_expr} AS raw_st_nl,
        norm_lex(regexp_replace(COALESCE({poi_street_fr_expr}, ''), '^\s*[0-9]+[A-Za-z]?\s+|\s+[0-9]+[A-Za-z]?\s*$', '', 'g')) AS p_norm_fr,
        norm_lex(regexp_replace(COALESCE({poi_street_nl_expr}, ''), '^\s*[0-9]+[A-Za-z]?\s+|\s+[0-9]+[A-Za-z]?\s*$', '', 'g')) AS p_norm_nl,
        NULLIF(regexp_extract(COALESCE({poi_street_fr_expr}, ''), '(?:^|\s)([0-9]+[A-Za-z]?)(?:\s|$)', 1), '') AS house_number,
        NULLIF(REGEXP_REPLACE(COALESCE(CAST(misc.postcode AS VARCHAR), ''), '^[A-Za-z\-\s]+', ''), '') AS postcode,
        h3_cell::BIGINT AS h3_r9, ST_Centroid(geometry) AS pt_3812, ST_X(ST_Centroid(geometry)) AS px, ST_Y(ST_Centroid(geometry)) AS py
    FROM {flt_poi_expr} WHERE geometry IS NOT NULL
),
poi_bld AS (
    SELECT p.entity_id AS poi_id, b.entity_id AS building_id, ROUND(ST_Distance(p.pt_3812, b.geometry), 2) AS bld_dist_m
    FROM raw_pois p JOIN tmp_master_buildings b
      ON p.px >= b.xmin - {poi_to_bld_max_dist_m} AND p.px <= b.xmax + {poi_to_bld_max_dist_m}
     AND p.py >= b.ymin - {poi_to_bld_max_dist_m} AND p.py <= b.ymax + {poi_to_bld_max_dist_m} AND ST_DWithin(p.pt_3812, b.geometry, {poi_to_bld_max_dist_m})
    QUALIFY row_number() OVER (PARTITION BY p.entity_id ORDER BY ST_Distance(p.pt_3812, b.geometry) ASC, b.entity_id ASC) = 1
)
SELECT p.entity_id, p.has_name, p.primary_cat, p.secondary_cat, p.brand_name,
    LOWER(REGEXP_REPLACE('poi_' || p.primary_cat || '__' || p.secondary_cat, '[^a-zA-Z0-9_]+', '_', 'g'))::VARCHAR AS tuple_slug,
    p.name_fr, p.name_nl, COALESCE(p.raw_st_fr, m.street_fr) AS street_fr, COALESCE(p.raw_st_nl, m.street_nl) AS street_nl,
    p.house_number, p.postcode, pb.building_id, m.segment_id, m.magnet_id, m.h3_res12, m.h3_res11, COALESCE(m.h3_res9, p.h3_r9) AS h3_res9,
    ROUND(ST_Distance(p.pt_3812, m.pt_0d_3812), 2)::DOUBLE AS dist_centroid_m,
    ROUND(COALESCE(pb.bld_dist_m, ST_Distance(p.pt_3812, m.pt_0d_3812)), 2)::DOUBLE AS dist_facade_m
FROM raw_pois p LEFT JOIN poi_bld pb ON p.entity_id = pb.poi_id
LEFT JOIN tmp_mag_ring9 m ON p.h3_r9 = m.ring_r9 AND ST_DWithin(p.pt_3812, m.pt_0d_3812, {poi_snap_max_dist_m})
QUALIFY row_number() OVER (PARTITION BY p.entity_id ORDER BY
    CASE WHEN (p.p_norm_fr != '' AND (list_contains(m.all_norms_fr, p.p_norm_fr) OR list_contains(m.all_norms_nl, p.p_norm_fr)))
           OR (p.p_norm_nl != '' AND (list_contains(m.all_norms_nl, p.p_norm_nl) OR list_contains(m.all_norms_fr, p.p_norm_nl)))
         THEN 0 ELSE 1 END ASC, ST_Distance(p.pt_3812, m.pt_0d_3812) ASC NULLS LAST, m.h3_res12 ASC) = 1;

CREATE OR REPLACE TEMP TABLE tmp_link_bld_active AS
SELECT building_id AS entity_id, magnet_id, h3_res12, h3_res11, h3_res9, segment_id, street_fr, street_nl, dist_centroid_m, dist_facade_m, 'OFFICIAL_BOSA_DOOR'::VARCHAR AS link_source
FROM tmp_addr_magnet_links WHERE building_id IS NOT NULL AND magnet_id IS NOT NULL
UNION ALL
SELECT entity_id, magnet_id, h3_res12, h3_res11, h3_res9, segment_id, street_fr, street_nl, dist_centroid_m, dist_facade_m, 'FACADE_FOOTPRINT'::VARCHAR AS link_source
FROM tmp_bld_magnet_dists WHERE dist_facade_m <= {bld_active_facade_max_dist_m}
UNION ALL
SELECT building_id AS entity_id, magnet_id, h3_res12, h3_res11, h3_res9, segment_id, street_fr, street_nl, dist_centroid_m, dist_facade_m, 'POI_HOST'::VARCHAR AS link_source
FROM tmp_poi_magnet_links WHERE building_id IS NOT NULL AND magnet_id IS NOT NULL;

CREATE OR REPLACE TEMP TABLE tmp_bld_links_agg AS
WITH fb AS (
    SELECT entity_id, FIRST(magnet_id ORDER BY dist_facade_m ASC) AS fb_mag_id, FIRST(segment_id ORDER BY dist_facade_m ASC) AS fb_seg_id,
        FIRST(h3_res12 ORDER BY dist_facade_m ASC) AS fb_r12, FIRST(h3_res11 ORDER BY dist_facade_m ASC) AS fb_r11, FIRST(h3_res9 ORDER BY dist_facade_m ASC) AS fb_r9,
        FIRST(street_fr ORDER BY dist_facade_m ASC) AS fb_fr, FIRST(street_nl ORDER BY dist_facade_m ASC) AS fb_nl,
        MIN(dist_centroid_m) AS fb_cent_m, MIN(dist_facade_m) AS fb_fac_m
    FROM tmp_bld_magnet_dists WHERE dist_facade_m <= {bld_fallback_max_dist_m} GROUP BY 1
),
act AS (
    SELECT entity_id,
        FIRST(magnet_id ORDER BY CASE link_source WHEN 'OFFICIAL_BOSA_DOOR' THEN 0 WHEN 'FACADE_FOOTPRINT' THEN 1 ELSE 2 END ASC, dist_facade_m ASC) AS act_mag_id,
        FIRST(segment_id ORDER BY CASE link_source WHEN 'OFFICIAL_BOSA_DOOR' THEN 0 WHEN 'FACADE_FOOTPRINT' THEN 1 ELSE 2 END ASC, dist_facade_m ASC) AS act_seg_id,
        FIRST(h3_res12 ORDER BY CASE link_source WHEN 'OFFICIAL_BOSA_DOOR' THEN 0 WHEN 'FACADE_FOOTPRINT' THEN 1 ELSE 2 END ASC, dist_facade_m ASC) AS act_r12,
        FIRST(h3_res11 ORDER BY CASE link_source WHEN 'OFFICIAL_BOSA_DOOR' THEN 0 WHEN 'FACADE_FOOTPRINT' THEN 1 ELSE 2 END ASC, dist_facade_m ASC) AS act_r11,
        FIRST(h3_res9 ORDER BY CASE link_source WHEN 'OFFICIAL_BOSA_DOOR' THEN 0 WHEN 'FACADE_FOOTPRINT' THEN 1 ELSE 2 END ASC, dist_facade_m ASC) AS act_r9,
        list_sort(list_distinct(list(magnet_id))) AS act_mag_ids,
        FIRST(street_fr) FILTER (WHERE street_fr IS NOT NULL) AS act_fr, FIRST(street_nl) FILTER (WHERE street_nl IS NOT NULL) AS act_nl,
        MIN(dist_centroid_m) AS act_cent_m, MIN(dist_facade_m) AS act_fac_m
    FROM tmp_link_bld_active GROUP BY 1
)
SELECT COALESCE(a.entity_id, f.entity_id) AS entity_id, COALESCE(a.act_seg_id, f.fb_seg_id) AS segment_id, COALESCE(a.act_mag_id, f.fb_mag_id) AS magnet_id,
    COALESCE(a.act_mag_ids, CASE WHEN f.fb_mag_id IS NOT NULL THEN [f.fb_mag_id] ELSE []::VARCHAR[] END) AS magnet_ids,
    COALESCE(a.act_r12, f.fb_r12) AS h3_res12, COALESCE(a.act_r11, f.fb_r11) AS h3_res11, COALESCE(a.act_r9, f.fb_r9) AS h3_res9,
    COALESCE(a.act_fr, f.fb_fr) AS street_fr, COALESCE(a.act_nl, f.fb_nl) AS street_nl,
    COALESCE(f.fb_cent_m, a.act_cent_m)::DOUBLE AS dist_centroid_m, COALESCE(f.fb_fac_m, a.act_fac_m)::DOUBLE AS dist_facade_m
FROM act a FULL OUTER JOIN fb f ON a.entity_id = f.entity_id;

CREATE OR REPLACE TEMP TABLE tmp_daas_nuisance_res12 AS
WITH u_geom AS (
    SELECT (SELECT ST_Union_Agg(geometry) FROM {hw_road_expr} WHERE CAST(misc.class AS VARCHAR) IN ('motorway', 'trunk') HAVING COUNT(*) > 0) AS g_mw,
        (SELECT ST_Union_Agg(geometry) FROM {hw_road_expr} WHERE CAST(misc.class AS VARCHAR) = 'primary' HAVING COUNT(*) > 0) AS g_pr,
        (SELECT ST_Union_Agg(geometry) FROM {flt_route_expr} WHERE CAST(misc.route_type AS VARCHAR) IN ('2', 'route_rail', 'rail') HAVING COUNT(*) > 0) AS g_rl,
        (SELECT ST_Union_Agg(geometry) FROM {flt_route_expr} WHERE CAST(misc.route_type AS VARCHAR) IN ('0', 'route_tram', 'tram') HAVING COUNT(*) > 0) AS g_tr,
        (SELECT ST_Union_Agg(geometry) FROM {flt_route_expr} WHERE CAST(misc.route_type AS VARCHAR) IN ('3', 'route_bus', 'bus') HAVING COUNT(*) > 0) AS g_bu,
        (SELECT ST_Union_Agg(geometry) FROM tmp_master_buildings WHERE raw_subtype = 'industrial' HAVING COUNT(*) > 0) AS g_in,
        (SELECT ST_Union_Agg(ST_Point(m.x_3812, m.y_3812)) FROM tmp_poi_magnet_links p JOIN tmp_road_magnets m ON p.h3_res12 = m.h3_res12 WHERE p.primary_cat IN ('bar', 'pub', 'nightclub', 'fast_food_restaurant') HAVING COUNT(*) > 0) AS g_nl
)
SELECT m.h3_res12, ROUND(COALESCE(CASE WHEN NOT ST_IsEmpty(u.g_mw) THEN ST_Distance(m.pt_0d_3812, u.g_mw) END, {fb_mw}), 1)::DOUBLE AS dist_motorway_track_m,
    ROUND(COALESCE(CASE WHEN NOT ST_IsEmpty(u.g_pr) THEN ST_Distance(m.pt_0d_3812, u.g_pr) END, {fb_pr}), 1)::DOUBLE AS dist_primary_track_m, ROUND(COALESCE(CASE WHEN NOT ST_IsEmpty(u.g_rl) THEN ST_Distance(m.pt_0d_3812, u.g_rl) END, {fb_rl}), 1)::DOUBLE AS dist_rail_track_m,
    ROUND(COALESCE(CASE WHEN NOT ST_IsEmpty(u.g_tr) THEN ST_Distance(m.pt_0d_3812, u.g_tr) END, {fb_tr}), 1)::DOUBLE AS dist_tram_track_m, ROUND(COALESCE(CASE WHEN NOT ST_IsEmpty(u.g_bu) THEN ST_Distance(m.pt_0d_3812, u.g_bu) END, {fb_bu}), 1)::DOUBLE AS dist_bus_route_m,
    ROUND(COALESCE(CASE WHEN NOT ST_IsEmpty(u.g_in) THEN ST_Distance(m.pt_0d_3812, u.g_in) END, {fb_in}), 1)::DOUBLE AS dist_industrial_m, ROUND(COALESCE(CASE WHEN NOT ST_IsEmpty(u.g_nl) THEN ST_Distance(m.pt_0d_3812, u.g_nl) END, {fb_nl}), 1)::DOUBLE AS dist_nightlife_m
FROM tmp_road_magnets m CROSS JOIN u_geom u;
