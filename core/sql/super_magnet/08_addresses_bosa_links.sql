-- core/sql/super_magnet/08_addresses_bosa_links.sql
-- VERSION ID: 02
-- [REG-SUPER-01] Matches BOSA addresses to buildings and official street magnets (OFFICIAL_BOSA_DOOR).

CREATE OR REPLACE TEMP TABLE tmp_raw_addresses AS
SELECT {addr_id_expr}::VARCHAR AS entity_id,
    {addr_street_fr_expr} AS street_fr,
    {addr_street_nl_expr} AS street_nl,
    norm_lex({addr_street_fr_expr}) AS street_norm_fr,
    norm_lex({addr_street_nl_expr}) AS street_norm_nl,
    NULLIF(TRIM(CAST(misc.number AS VARCHAR)), '') AS house_number,
    NULLIF(TRIM(CAST(misc.unit AS VARCHAR)), '') AS unit,
    NULLIF(REGEXP_REPLACE(COALESCE(CAST(misc.postcode AS VARCHAR), ''), '^[A-Za-z\-\s]+', ''), '') AS postcode,
    h3_cell::BIGINT AS h3_r9, ST_Centroid(geometry) AS pt_3812, ST_X(ST_Centroid(geometry)) AS x, ST_Y(ST_Centroid(geometry)) AS y
FROM {flt_addr_expr} WHERE geometry IS NOT NULL;

CREATE OR REPLACE TEMP TABLE tmp_addr_bld_match AS
SELECT a.entity_id AS address_id, b.entity_id AS building_id, ROUND(ST_Distance(a.pt_3812, b.geometry), 2)::DOUBLE AS dist_to_bld_m
FROM tmp_raw_addresses a JOIN tmp_master_buildings b
  ON a.x >= b.xmin - {addr_to_bld_max_dist_m} AND a.x <= b.xmax + {addr_to_bld_max_dist_m}
 AND a.y >= b.ymin - {addr_to_bld_max_dist_m} AND a.y <= b.ymax + {addr_to_bld_max_dist_m}
 AND ST_DWithin(a.pt_3812, b.geometry, {addr_to_bld_max_dist_m})
QUALIFY row_number() OVER (PARTITION BY a.entity_id ORDER BY ST_Distance(a.pt_3812, b.geometry) ASC, b.entity_id ASC) = 1;

CREATE OR REPLACE TEMP TABLE tmp_addr_magnet_links AS
SELECT a.entity_id, a.street_fr, a.street_nl, a.house_number, a.unit, a.postcode, a.h3_r9,
    ab.building_id, m.magnet_id, m.segment_id, m.h3_res12, m.h3_res11, m.h3_res9,
    ROUND(ST_Distance(a.pt_3812, m.pt_0d_3812), 2)::DOUBLE AS dist_centroid_m,
    ROUND(COALESCE(ab.dist_to_bld_m, ST_Distance(a.pt_3812, m.pt_0d_3812)), 2)::DOUBLE AS dist_facade_m
FROM tmp_raw_addresses a LEFT JOIN tmp_addr_bld_match ab ON a.entity_id = ab.address_id
LEFT JOIN tmp_mag_ring9 m ON a.h3_r9 = m.ring_r9 AND ST_DWithin(a.pt_3812, m.pt_0d_3812, {poi_snap_max_dist_m})
QUALIFY row_number() OVER (PARTITION BY a.entity_id ORDER BY
    CASE WHEN (a.street_norm_fr != '' AND (jaro_winkler_similarity(a.street_norm_fr, m.street_norm_fr) >= 0.85 OR jaro_winkler_similarity(a.street_norm_fr, m.street_norm_nl) >= 0.85))
           OR (a.street_norm_nl != '' AND (jaro_winkler_similarity(a.street_norm_nl, m.street_norm_nl) >= 0.85 OR jaro_winkler_similarity(a.street_norm_nl, m.street_norm_fr) >= 0.85))
         THEN 0 ELSE 1 END ASC, ST_Distance(a.pt_3812, m.pt_0d_3812) ASC NULLS LAST, m.h3_res12 ASC) = 1;
