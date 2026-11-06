-- core/sql/super_magnet/09_buildings_final_and_pois.sql
-- VERSION ID: 03
-- [REG-SUPER-01] Consolidates BOSA building stats and snaps POIs to buildings and road magnets.

CREATE OR REPLACE TEMP TABLE tmp_bld_bosa_stats AS
SELECT building_id, COUNT(*)::INTEGER AS bosa_total_addrs, COUNT(DISTINCT house_number)::INTEGER AS bosa_distinct_numbers,
    COUNT(*) FILTER (WHERE unit IS NOT NULL AND unit != '')::INTEGER AS bosa_units_cnt,
    FIRST(street_fr ORDER BY house_number ASC) AS bosa_street_fr, FIRST(street_nl ORDER BY house_number ASC) AS bosa_street_nl,
    FIRST(house_number ORDER BY house_number ASC) AS bosa_number, FIRST(postcode ORDER BY postcode ASC) AS bosa_postcode,
    list_distinct(list(magnet_id ORDER BY dist_centroid_m ASC) FILTER (WHERE magnet_id IS NOT NULL)) AS bosa_magnet_ids,
    MAX(CASE WHEN regexp_matches(COALESCE(unit, ''), '^[0-9]{{4}}$') AND TRY_CAST(SUBSTR(unit, 1, 2) AS INTEGER) BETWEEN 1 AND 35 THEN TRY_CAST(SUBSTR(unit, 1, 2) AS INTEGER) + 1
             WHEN regexp_matches(COALESCE(unit, ''), '^[0-9]{{3}}$') AND TRY_CAST(SUBSTR(unit, 1, 1) AS INTEGER) BETWEEN 1 AND 9 THEN TRY_CAST(SUBSTR(unit, 1, 1) AS INTEGER) + 1
             ELSE NULL END) AS bosa_floor_hint
FROM tmp_addr_magnet_links WHERE building_id IS NOT NULL GROUP BY building_id;

CREATE OR REPLACE TEMP TABLE tmp_poi_magnet_links AS
WITH raw_pois AS (
    SELECT {poi_id_expr}::VARCHAR AS entity_id, COALESCE(has_name, TRUE)::BOOLEAN AS has_name,
        COALESCE(NULLIF(TRIM(CAST(misc.basic_category AS VARCHAR)), ''), 'unclassified') AS primary_cat,
        COALESCE(NULLIF(TRIM(CAST(misc.category AS VARCHAR)), ''), 'unclassified') AS secondary_cat,
        {poi_name_fr_expr} AS name_fr,
        {poi_name_nl_expr} AS name_nl,
        {poi_brand_expr} AS brand_name, {poi_street_fr_expr} AS street_fr,
        {poi_street_nl_expr} AS street_nl,
        NULLIF(REGEXP_REPLACE(COALESCE(CAST(misc.postcode AS VARCHAR), ''), '^[A-Za-z\-\s]+', ''), '') AS postcode,
        h3_cell::BIGINT AS h3_r9, ST_Centroid(geometry) AS pt_3812, ST_X(ST_Centroid(geometry)) AS x, ST_Y(ST_Centroid(geometry)) AS y
    FROM {flt_poi_expr} WHERE geometry IS NOT NULL
),
poi_bld AS (
    SELECT p.entity_id AS poi_id, b.entity_id AS building_id, ROUND(ST_Distance(p.pt_3812, b.geometry), 2) AS bld_dist_m
    FROM raw_pois p JOIN tmp_master_buildings b
      ON p.x >= b.xmin - {poi_to_bld_max_dist_m} AND p.x <= b.xmax + {poi_to_bld_max_dist_m}
     AND p.y >= b.ymin - {poi_to_bld_max_dist_m} AND p.y <= b.ymax + {poi_to_bld_max_dist_m} AND ST_DWithin(p.pt_3812, b.geometry, {poi_to_bld_max_dist_m})
    QUALIFY row_number() OVER (PARTITION BY p.entity_id ORDER BY ST_Distance(p.pt_3812, b.geometry) ASC, b.entity_id ASC) = 1
)
SELECT p.entity_id, p.has_name, p.primary_cat, p.secondary_cat, p.brand_name,
    ('poi_' || LOWER(p.primary_cat) || '__' || LOWER(p.secondary_cat))::VARCHAR AS tuple_slug,
    p.name_fr, p.name_nl, COALESCE(p.street_fr, m.street_fr) AS street_fr, COALESCE(p.street_nl, m.street_nl) AS street_nl,
    p.postcode, pb.building_id, m.segment_id, m.magnet_id,
    COALESCE(bs.bosa_magnet_ids, CASE WHEN m.magnet_id IS NOT NULL THEN [m.magnet_id] ELSE []::VARCHAR[] END) AS magnet_ids,
    m.h3_res12, m.h3_res11, COALESCE(m.h3_res9, p.h3_r9) AS h3_res9,
    ROUND(ST_Distance(p.pt_3812, m.pt_0d_3812), 2)::DOUBLE AS dist_centroid_m,
    ROUND(COALESCE(pb.bld_dist_m, ST_Distance(p.pt_3812, m.pt_0d_3812)), 2)::DOUBLE AS dist_facade_m
FROM raw_pois p LEFT JOIN poi_bld pb ON p.entity_id = pb.poi_id LEFT JOIN tmp_bld_bosa_stats bs ON pb.building_id = bs.building_id
LEFT JOIN tmp_mag_ring9 m ON p.h3_r9 = m.ring_r9 AND ST_DWithin(p.pt_3812, m.pt_0d_3812, {poi_snap_max_dist_m})
QUALIFY row_number() OVER (PARTITION BY p.entity_id ORDER BY ST_Distance(p.pt_3812, m.pt_0d_3812) ASC NULLS LAST, m.h3_res12 ASC) = 1;
