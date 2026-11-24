-- core/sql/snap_facade_entities_res12/03_bosa_3d_and_final_tables.sql
-- [REG-SUPER-01], [REG-WIDE-02] & [GLOBAL-ARC-50] BOSA anti-clone residential lock, 3D floor cascade & 3 GeoParquet tables.

CREATE OR REPLACE TEMP TABLE tmp_bld_3d_enriched AS
WITH bosa_parsed AS (
    SELECT entity_id, building_id, street_fr, street_nl, house_number, unit, postcode,
        COALESCE(TRY_CAST(regexp_extract(UPPER(TRIM(COALESCE(unit, ''))), '^[A-D][\./\-_]?([1-9][0-2][0-9])$', 1) AS INTEGER), TRY_CAST(regexp_replace(TRIM(COALESCE(unit, '')), '^0+', '') AS INTEGER)) AS u_int,
        COALESCE(TRY_CAST(regexp_extract(UPPER(TRIM(COALESCE(unit, ''))), '(?:^|RC)\s*\+\s*([1-9]|1[0-9]|2[0-5])(?:E|ER|EME|AV|AR|D|G)?$', 1) AS INTEGER), TRY_CAST(regexp_extract(UPPER(TRIM(COALESCE(unit, ''))), '^0*([1-9]|1[0-9]|2[0-5])(?:[\./\-_][0-9A-Z]+|AV|AR|E|ER|EME|[A-H])$', 1) AS INTEGER)) AS u_pfx_floor
    FROM tmp_addr_magnet_links WHERE building_id IS NOT NULL AND NOT regexp_matches(UPPER(TRIM(COALESCE(unit, ''))), '^B(?:T|TE|OITE)?[\./\-_ ]*[0-9]+$')
), bosa_agg AS (
    SELECT building_id, COUNT(*)::INTEGER AS n_addrs, COUNT(DISTINCT unit) FILTER (WHERE unit IS NOT NULL AND unit != '')::INTEGER AS n_units,
        FIRST(street_fr ORDER BY entity_id ASC) FILTER (WHERE street_fr IS NOT NULL) AS bosa_st_fr, FIRST(street_nl ORDER BY entity_id ASC) FILTER (WHERE street_nl IS NOT NULL) AS bosa_st_nl,
        FIRST(house_number ORDER BY entity_id ASC) FILTER (WHERE house_number IS NOT NULL) AS bosa_num, FIRST(unit ORDER BY entity_id ASC) FILTER (WHERE unit IS NOT NULL) AS bosa_unit, FIRST(postcode ORDER BY entity_id ASC) FILTER (WHERE postcode IS NOT NULL) AS bosa_pc,
        MAX(FLOOR(u_int / 100.0)) FILTER (WHERE u_int BETWEEN 101 AND 2529 AND (u_int % 100) BETWEEN 1 AND 29)::DOUBLE AS max_hundred_floor,
        COUNT(DISTINCT unit) FILTER (WHERE u_int BETWEEN 101 AND 2529 AND (u_int % 100) BETWEEN 1 AND 29)::INTEGER AS n_hundred_units, MAX(u_pfx_floor) FILTER (WHERE u_pfx_floor BETWEEN 1 AND 25)::DOUBLE AS max_pfx_floor
    FROM bosa_parsed GROUP BY 1
), poi_imp AS (
    SELECT building_id, FIRST(primary_cat ORDER BY dist_facade_m ASC, entity_id ASC) AS poi_cls,
        FIRST(CASE WHEN primary_cat IN ('place_of_learning', 'elementary_school', 'middle_school', 'high_school', 'college_university', 'preschool', 'education', 'specialty_school', 'child_care_and_day_care', 'day_care_preschool', 'campus_building', 'educational_facility') THEN 'education' WHEN primary_cat IN ('hospital', 'pharmacy', 'pharmacy_and_drug_store', 'doctors_office', 'dental_clinic', 'health_care', 'outpatient_care_facility', 'specialized_health_care', 'physical_medicine_and_rehabilitation', 'physical_therapy', 'behavioral_or_mental_health_clinic', 'pediatric_clinic', 'vision_or_eye_care_clinic', 'primary_care_or_general_clinic', 'urgent_care_clinic', 'diagnostics_imaging_or_lab_service') THEN 'medical' WHEN primary_cat LIKE '%_place_of_worship' THEN 'religious' WHEN primary_cat IN ('government_office', 'post_office', 'library', 'museum', 'cultural_center', 'community_center') THEN 'civic' WHEN primary_cat IN ('sport_or_fitness_facility', 'gym', 'fitness_studio', 'theatre_venue', 'stadium_arena', 'swimming_pool', 'sport_or_recreation_club', 'sports_and_recreation', 'sport_court', 'sport_field', 'playground', 'movie_theater') THEN 'entertainment' WHEN primary_cat IN ('train_station', 'metro_station', 'bus_station', 'parking', 'parking_garage', 'park_and_ride', 'ev_charging_station') THEN 'transportation' ELSE 'commercial' END ORDER BY dist_facade_m ASC, entity_id ASC) AS poi_sub,
        FIRST(street_fr ORDER BY dist_facade_m ASC, entity_id ASC) FILTER (WHERE street_fr IS NOT NULL) AS poi_st_fr, FIRST(street_nl ORDER BY dist_facade_m ASC, entity_id ASC) FILTER (WHERE street_nl IS NOT NULL) AS poi_st_nl, FIRST(house_number ORDER BY dist_facade_m ASC, entity_id ASC) FILTER (WHERE house_number IS NOT NULL) AS poi_num, FIRST(postcode ORDER BY dist_facade_m ASC, entity_id ASC) FILTER (WHERE postcode IS NOT NULL) AS poi_pc
    FROM tmp_poi_magnet_links WHERE building_id IS NOT NULL GROUP BY 1
), base_3d AS (
    SELECT b.entity_id, b.has_name, b.raw_subtype, b.raw_class, b.name_fr, b.name_nl, b.h3_r9, b.area_2d_m2, b.geometry,
        CASE WHEN b.raw_subtype NOT IN ('unclassified', '<NULL>', '') THEN b.raw_subtype WHEN COALESCE(ba.n_units, 0) >= {min_bosa_units_lock_res} OR COALESCE(ba.n_addrs, 0) >= {min_bosa_addrs_lock_res} THEN 'residential'
             WHEN pi.poi_sub IS NOT NULL AND COALESCE(ba.n_units, 0) = 0 AND COALESCE(ba.n_addrs, 0) <= 1 THEN pi.poi_sub WHEN COALESCE(ba.n_addrs, 0) > 0 THEN 'residential' ELSE 'unclassified' END AS primary_cat,
        CASE WHEN b.raw_class NOT IN ('unclassified', '<NULL>', '') THEN b.raw_class WHEN b.raw_subtype NOT IN ('residential', 'unclassified', '<NULL>', '') THEN COALESCE(NULLIF(pi.poi_cls, b.raw_subtype), 'unclassified')
             WHEN COALESCE(ba.n_units, 0) >= {min_bosa_units_lock_res} OR COALESCE(ba.n_addrs, 0) >= {min_bosa_addrs_lock_res} THEN 'apartments' WHEN pi.poi_cls IS NOT NULL AND COALESCE(ba.n_units, 0) = 0 AND COALESCE(ba.n_addrs, 0) <= 1 THEN pi.poi_cls
             WHEN COALESCE(ba.n_addrs, 0) > 0 THEN 'house' ELSE 'unclassified' END AS secondary_cat,
        (b.raw_subtype IN ('unclassified', '<NULL>', '') AND (COALESCE(ba.n_units, 0) >= {min_bosa_units_lock_res} OR COALESCE(ba.n_addrs, 0) >= {min_bosa_addrs_lock_res}) AND pi.poi_sub IS NOT NULL)::BOOLEAN AS is_residential_locked,
        COALESCE(ba.n_addrs, 0)::INTEGER AS n_addrs, COALESCE(ba.n_units, 0)::INTEGER AS n_units, COALESCE(ba.bosa_st_fr, pi.poi_st_fr) AS bosa_street_fr, COALESCE(ba.bosa_st_nl, pi.poi_st_nl) AS bosa_street_nl, COALESCE(ba.bosa_num, pi.poi_num) AS bosa_number, ba.bosa_unit, COALESCE(ba.bosa_pc, pi.poi_pc) AS bosa_postcode,
        CASE WHEN ba.n_hundred_units >= 2 AND ba.max_hundred_floor IS NOT NULL THEN LEAST(25.0, ba.max_hundred_floor + 1.0) WHEN ba.max_pfx_floor IS NOT NULL THEN LEAST(25.0, ba.max_pfx_floor + 1.0) ELSE NULL END AS unit_decoded_floors,
        LEAST(12.0, GREATEST(2.0, CEIL(COALESCE(ba.n_units, 0) / GREATEST(1.5, b.area_2d_m2 / {gross_area_per_unit_m2})))) AS density_est_floors, b.raw_floors, b.raw_height_m
    FROM tmp_master_buildings b LEFT JOIN bosa_agg ba ON b.entity_id = ba.building_id LEFT JOIN poi_imp pi ON b.entity_id = pi.building_id
)
SELECT *, LOWER(REGEXP_REPLACE('bld_' || primary_cat || '__' || secondary_cat, '[^a-zA-Z0-9_]+', '_', 'g'))::VARCHAR AS tuple_slug,
    COALESCE(CAST(raw_floors AS DOUBLE), ROUND(CAST(raw_height_m AS DOUBLE) / {default_floor_height_m}), unit_decoded_floors, CASE WHEN n_units >= 2 THEN density_est_floors WHEN n_addrs >= 3 THEN LEAST(6.0, GREATEST(2.0, CEIL(n_addrs / GREATEST(1.5, area_2d_m2 / {gross_area_per_unit_m2})))) WHEN primary_cat IN ('commercial', 'education', 'medical', 'civic') THEN 3.0 ELSE 2.0 END)::DOUBLE AS est_floors,
    CASE WHEN raw_height_m IS NOT NULL OR raw_floors IS NOT NULL THEN 1.0 WHEN unit_decoded_floors IS NOT NULL THEN 0.95 WHEN n_units >= 2 OR n_addrs >= 3 THEN 0.80 ELSE 0.35 END::DOUBLE AS bld_3d_conf
FROM base_3d;

CREATE OR REPLACE TABLE {out_building_3d_table} AS
SELECT b.entity_id::VARCHAR AS entity_id, COALESCE(b.has_name, FALSE)::BOOLEAN AS has_name, b.raw_subtype::VARCHAR AS raw_subtype, b.raw_class::VARCHAR AS raw_class,
    b.primary_cat::VARCHAR AS primary_cat, b.secondary_cat::VARCHAR AS secondary_cat, b.tuple_slug::VARCHAR AS tuple_slug, COALESCE(b.is_residential_locked, FALSE)::BOOLEAN AS is_residential_locked,
    b.name_fr::VARCHAR AS name_fr, b.name_nl::VARCHAR AS name_nl, b.bosa_street_fr::VARCHAR AS bosa_street_fr, b.bosa_street_nl::VARCHAR AS bosa_street_nl,
    b.bosa_number::VARCHAR AS bosa_number, b.bosa_unit::VARCHAR AS bosa_unit, b.bosa_postcode::VARCHAR AS bosa_postcode, b.n_addrs::INTEGER AS n_addrs, b.n_units::INTEGER AS n_units,
    b.area_2d_m2::DOUBLE AS area_2d_m2, b.raw_height_m::DOUBLE AS raw_height_m, b.raw_floors::INTEGER AS raw_floors, b.est_floors::DOUBLE AS est_floors, b.bld_3d_conf::DOUBLE AS bld_3d_conf,
    bl.segment_id::VARCHAR AS segment_id, bl.magnet_id::VARCHAR AS magnet_id, COALESCE(bl.magnet_ids, []::VARCHAR[])::VARCHAR[] AS magnet_ids,
    COALESCE(bl.h3_res12, 0)::BIGINT AS h3_res12, COALESCE(bl.h3_res11, 0)::BIGINT AS h3_res11, COALESCE(bl.h3_res9, b.h3_r9)::BIGINT AS h3_res9,
    bl.dist_centroid_m::DOUBLE AS dist_centroid_m, bl.dist_facade_m::DOUBLE AS dist_facade_m, ST_Multi(ST_Centroid(b.geometry))::GEOMETRY('EPSG:3812') AS geometry
FROM tmp_bld_3d_enriched b LEFT JOIN tmp_bld_links_agg bl ON b.entity_id = bl.entity_id ORDER BY COALESCE(bl.h3_res12, 0) ASC, COALESCE(bl.h3_res9, b.h3_r9) ASC, b.entity_id ASC;

CREATE OR REPLACE TABLE {out_magnet_bosa_stats_table} AS
WITH bld_agg AS (SELECT magnet_id, COUNT(DISTINCT entity_id)::SMALLINT AS n_buildings FROM tmp_link_bld_active GROUP BY 1),
addr_agg AS (
    SELECT magnet_id, FIRST(postcode ORDER BY entity_id ASC) FILTER (WHERE postcode IS NOT NULL AND postcode != '') AS dir_pc,
        FIRST(street_fr ORDER BY entity_id ASC) FILTER (WHERE street_fr IS NOT NULL AND street_fr != '') AS dir_fr, FIRST(street_nl ORDER BY entity_id ASC) FILTER (WHERE street_nl IS NOT NULL AND street_nl != '') AS dir_nl,
        list_sort(list_distinct(list(house_number) FILTER (WHERE house_number IS NOT NULL AND house_number != ''))) AS house_numbers,
        COUNT(DISTINCT house_number) FILTER (WHERE house_number IS NOT NULL AND house_number != '')::SMALLINT AS n_house_numbers,
        COUNT(DISTINCT (COALESCE(house_number, '') || '#' || COALESCE(unit, ''))) FILTER (WHERE unit IS NOT NULL AND unit != '')::SMALLINT AS n_bosa_units, COUNT(DISTINCT entity_id)::SMALLINT AS n_addresses
    FROM tmp_addr_magnet_links WHERE magnet_id IS NOT NULL GROUP BY 1
),
seg_pc AS (SELECT segment_id, FIRST(postcode ORDER BY entity_id ASC) FILTER (WHERE postcode IS NOT NULL) AS s_pc, FIRST(street_fr ORDER BY entity_id ASC) FILTER (WHERE street_fr IS NOT NULL) AS s_fr, FIRST(street_nl ORDER BY entity_id ASC) FILTER (WHERE street_nl IS NOT NULL) AS s_nl FROM tmp_addr_magnet_links WHERE segment_id IS NOT NULL GROUP BY 1),
cell_pc AS (SELECT h3_r9 AS h3_res9, FIRST(postcode ORDER BY entity_id ASC) FILTER (WHERE postcode IS NOT NULL) AS c_pc FROM tmp_addr_magnet_links WHERE h3_r9 > 0 GROUP BY 1),
poi_agg AS (SELECT magnet_id, COUNT(DISTINCT entity_id)::SMALLINT AS n_pois FROM tmp_poi_magnet_links WHERE magnet_id IS NOT NULL GROUP BY 1),
lu_agg AS (SELECT mag_id AS magnet_id, COUNT(DISTINCT entity_id)::SMALLINT AS n_land_uses FROM (SELECT entity_id, unnest(magnet_ids) AS mag_id FROM tmp_lu_magnet_links) GROUP BY 1),
stop_agg AS (SELECT magnet_id, COUNT(DISTINCT entity_id)::SMALLINT AS n_stops FROM tmp_stop_magnet_links WHERE magnet_id IS NOT NULL GROUP BY 1),
rt_agg AS (SELECT h3_res12, MAX(n_routes)::SMALLINT AS n_routes, BOOL_OR(has_tram)::BOOLEAN AS has_tram, BOOL_OR(has_bus)::BOOLEAN AS has_bus FROM tmp_magnet_routes GROUP BY 1)
SELECT m.magnet_id::VARCHAR AS magnet_id, m.h3_res12::BIGINT AS h3_res12, m.h3_res11::BIGINT AS h3_res11, m.h3_res9::BIGINT AS h3_res9, m.h3_res8::BIGINT AS h3_res8, COALESCE(m.div_hash_id, 0)::BIGINT AS div_hash_id, m.segment_id::VARCHAR AS segment_id, m.road_class::VARCHAR AS road_class,
    COALESCE(a.dir_pc, sp.s_pc, cp.c_pc)::VARCHAR AS postcode, COALESCE(m.street_fr, a.dir_fr, sp.s_fr)::VARCHAR AS street_fr, COALESCE(m.street_nl, a.dir_nl, sp.s_nl)::VARCHAR AS street_nl,
    COALESCE(NULLIF(m.street_norm_fr, ''), norm_lex(COALESCE(a.dir_fr, sp.s_fr, '')))::VARCHAR AS street_norm_fr, COALESCE(NULLIF(m.street_norm_nl, ''), norm_lex(COALESCE(a.dir_nl, sp.s_nl, '')))::VARCHAR AS street_norm_nl,
    COALESCE(a.house_numbers, []::VARCHAR[])::VARCHAR[] AS house_numbers, (COALESCE(a.n_addresses, 0) > 0)::BOOLEAN AS has_bosa_address,
    COALESCE(b.n_buildings, 0)::SMALLINT AS n_buildings, COALESCE(a.n_house_numbers, 0)::SMALLINT AS n_house_numbers, COALESCE(a.n_bosa_units, 0)::SMALLINT AS n_bosa_units, COALESCE(a.n_addresses, 0)::SMALLINT AS n_addresses, ROUND(COALESCE(a.n_addresses::DOUBLE / NULLIF(a.n_house_numbers, 0), 1.0), 2)::DOUBLE AS verticality_ratio,
    COALESCE(p.n_pois, 0)::SMALLINT AS n_pois, COALESCE(l.n_land_uses, 0)::SMALLINT AS n_land_uses, COALESCE(s.n_stops, 0)::SMALLINT AS n_stops, COALESCE(rt.n_routes, 0)::SMALLINT AS n_routes, COALESCE(rt.has_tram, FALSE)::BOOLEAN AS has_tram, COALESCE(rt.has_bus, FALSE)::BOOLEAN AS has_bus
FROM tmp_road_magnets m LEFT JOIN bld_agg b ON m.magnet_id = b.magnet_id LEFT JOIN addr_agg a ON m.magnet_id = a.magnet_id LEFT JOIN seg_pc sp ON m.segment_id = sp.segment_id LEFT JOIN cell_pc cp ON m.h3_res9 = cp.h3_res9
LEFT JOIN poi_agg p ON m.magnet_id = p.magnet_id LEFT JOIN lu_agg l ON m.magnet_id = l.magnet_id LEFT JOIN stop_agg s ON m.magnet_id = s.magnet_id LEFT JOIN rt_agg rt ON m.h3_res12 = rt.h3_res12 ORDER BY m.h3_res12 ASC;

CREATE OR REPLACE TABLE {out_magnet_features_table} AS
WITH addr_export AS (
    SELECT FIRST(entity_id ORDER BY entity_id ASC) AS entity_id, FIRST(street_fr ORDER BY entity_id ASC) FILTER (WHERE street_fr IS NOT NULL) AS street_fr, FIRST(street_nl ORDER BY entity_id ASC) FILTER (WHERE street_nl IS NOT NULL) AS street_nl, FIRST(house_number ORDER BY entity_id ASC) FILTER (WHERE house_number IS NOT NULL) AS house_number,
        CASE WHEN COUNT(DISTINCT unit) FILTER (WHERE unit IS NOT NULL AND unit != '') > 1 THEN ('UNITS:' || COUNT(DISTINCT unit) FILTER (WHERE unit IS NOT NULL AND unit != '')::VARCHAR) ELSE FIRST(unit ORDER BY entity_id ASC) FILTER (WHERE unit IS NOT NULL) END AS unit,
        FIRST(postcode ORDER BY entity_id ASC) FILTER (WHERE postcode IS NOT NULL) AS postcode, FIRST(segment_id ORDER BY entity_id ASC) FILTER (WHERE segment_id IS NOT NULL) AS segment_id, FIRST(magnet_id ORDER BY entity_id ASC) FILTER (WHERE magnet_id IS NOT NULL) AS magnet_id,
        FIRST(h3_res12 ORDER BY entity_id ASC) FILTER (WHERE h3_res12 IS NOT NULL) AS h3_res12, FIRST(h3_res11 ORDER BY entity_id ASC) FILTER (WHERE h3_res11 IS NOT NULL) AS h3_res11, FIRST(COALESCE(h3_res9, h3_r9) ORDER BY entity_id ASC) AS h3_res9, MIN(dist_centroid_m)::DOUBLE AS dist_centroid_m, MIN(dist_facade_m)::DOUBLE AS dist_facade_m
    FROM tmp_addr_magnet_links GROUP BY CASE WHEN {addr_agg_by_hn_sql} THEN COALESCE(h3_res12, 0)::VARCHAR ELSE entity_id END, CASE WHEN {addr_agg_by_hn_sql} THEN COALESCE(building_id, '') ELSE '' END, CASE WHEN {addr_agg_by_hn_sql} THEN COALESCE(postcode, '') ELSE '' END, CASE WHEN {addr_agg_by_hn_sql} THEN COALESCE(street_fr, street_nl, '') ELSE '' END, CASE WHEN {addr_agg_by_hn_sql} THEN COALESCE(house_number, entity_id) ELSE '' END
),
r9_div AS (SELECT h3_res9, FIRST(div_hash_id ORDER BY h3_res12 ASC) AS div_hash_id FROM tmp_road_magnets WHERE div_hash_id > 0 GROUP BY 1),
unified AS (
    SELECT b.entity_id, 'BUILDING'::VARCHAR AS entity_role, 'buildings'::VARCHAR AS theme, 'building'::VARCHAR AS type, b.has_name, (b.n_addrs > 0)::BOOLEAN AS has_bosa_address, FALSE::BOOLEAN AS has_explicit_brand, b.primary_cat, b.secondary_cat, b.tuple_slug, b.name_fr, b.name_nl, COALESCE(b.bosa_street_fr, bl.street_fr) AS street_fr, COALESCE(b.bosa_street_nl, bl.street_nl) AS street_nl, b.bosa_number AS house_number, b.bosa_unit AS unit, b.bosa_postcode AS postcode, bl.segment_id, bl.magnet_id, COALESCE(bl.magnet_ids, []::VARCHAR[]) AS magnet_ids, bl.h3_res12, bl.h3_res11, COALESCE(bl.h3_res9, b.h3_r9) AS h3_res9, bl.dist_centroid_m, bl.dist_facade_m FROM tmp_bld_3d_enriched b LEFT JOIN tmp_bld_links_agg bl ON b.entity_id = bl.entity_id
    UNION ALL SELECT entity_id, 'LAND_USE'::VARCHAR, 'base'::VARCHAR, 'land_use'::VARCHAR, has_name, FALSE::BOOLEAN, FALSE::BOOLEAN, primary_cat, secondary_cat, tuple_slug, name_fr, name_nl, street_fr, street_nl, NULL::VARCHAR, NULL::VARCHAR, NULL::VARCHAR, segment_id, magnet_id, magnet_ids, h3_res12, h3_res11, h3_res9, dist_centroid_m, dist_facade_m FROM tmp_lu_magnet_links
    UNION ALL SELECT entity_id, 'ADDRESS'::VARCHAR, 'addresses'::VARCHAR, 'address'::VARCHAR, TRUE::BOOLEAN, TRUE::BOOLEAN, FALSE::BOOLEAN, COALESCE(postcode, 'unknown')::VARCHAR, COALESCE(street_fr, street_nl, 'unknown')::VARCHAR, '{address_tuple_slug}'::VARCHAR, NULL::VARCHAR, NULL::VARCHAR, street_fr, street_nl, house_number, unit, postcode, segment_id, magnet_id, CASE WHEN magnet_id IS NOT NULL THEN [magnet_id] ELSE []::VARCHAR[] END, h3_res12, h3_res11, h3_res9, dist_centroid_m, dist_facade_m FROM addr_export
    UNION ALL SELECT entity_id, 'POI'::VARCHAR, 'places'::VARCHAR, 'place'::VARCHAR, has_name, (building_id IS NOT NULL)::BOOLEAN, (brand_name IS NOT NULL AND TRIM(brand_name) != '')::BOOLEAN, primary_cat, secondary_cat, tuple_slug, name_fr, name_nl, street_fr, street_nl, house_number, NULL::VARCHAR, postcode, segment_id, magnet_id, CASE WHEN magnet_id IS NOT NULL THEN [magnet_id] ELSE []::VARCHAR[] END, h3_res12, h3_res11, h3_res9, dist_centroid_m, dist_facade_m FROM tmp_poi_magnet_links
    UNION ALL SELECT entity_id, 'TRANSIT_STOP'::VARCHAR, 'transit'::VARCHAR, 'stop'::VARCHAR, has_name, FALSE::BOOLEAN, FALSE::BOOLEAN, primary_cat, secondary_cat, tuple_slug, name_fr, name_nl, street_fr, street_nl, NULL::VARCHAR, NULL::VARCHAR, NULL::VARCHAR, segment_id, magnet_id, magnet_ids, h3_res12, h3_res11, h3_res9, dist_m, dist_m FROM tmp_stop_magnet_links
)
SELECT u.entity_id::VARCHAR AS entity_id, u.entity_role::VARCHAR AS entity_role, u.theme::VARCHAR AS theme, u.type::VARCHAR AS type, COALESCE(u.has_name, FALSE)::BOOLEAN AS has_name, COALESCE(u.has_bosa_address, FALSE)::BOOLEAN AS has_bosa_address, COALESCE(u.has_explicit_brand, FALSE)::BOOLEAN AS has_explicit_brand, u.primary_cat::VARCHAR AS primary_cat, u.secondary_cat::VARCHAR AS secondary_cat, u.tuple_slug::VARCHAR AS tuple_slug, u.name_fr::VARCHAR AS name_fr, u.name_nl::VARCHAR AS name_nl, u.street_fr::VARCHAR AS street_fr, u.street_nl::VARCHAR AS street_nl, u.house_number::VARCHAR AS house_number, u.unit::VARCHAR AS unit, u.postcode::VARCHAR AS postcode, u.segment_id::VARCHAR AS segment_id, u.magnet_id::VARCHAR AS magnet_id, u.magnet_ids::VARCHAR[] AS magnet_ids, COALESCE(u.h3_res12, 0)::BIGINT AS h3_res12, COALESCE(u.h3_res11, 0)::BIGINT AS h3_res11, u.h3_res9::BIGINT AS h3_res9, COALESCE(m.div_hash_id, rd.div_hash_id, 0)::BIGINT AS div_hash_id, u.dist_centroid_m::DOUBLE AS dist_centroid_m, u.dist_facade_m::DOUBLE AS dist_facade_m
FROM unified u LEFT JOIN tmp_road_magnets m ON u.h3_res12 = m.h3_res12 LEFT JOIN r9_div rd ON u.h3_res9 = rd.h3_res9 ORDER BY COALESCE(u.h3_res12, 0) ASC, u.entity_role ASC, u.entity_id ASC;
DROP TABLE IF EXISTS tmp_bld_3d_enriched; DROP TABLE IF EXISTS tmp_road_magnets;
