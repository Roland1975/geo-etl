-- core/sql/build_super_magnet_store/05_daas_morpho_road_nuisance.sql
-- VERSION ID: 02
-- [REG-SUPER-01] & [GLOBAL-ARC-25] BOSA 3D floor cascade, road stress, canopy, division_lookup & h3_res8 nuisance distances.

CREATE OR REPLACE TEMP TABLE tmp_bld_3d_enriched AS
WITH bosa_parsed AS (SELECT building_id, street_fr, street_nl, house_number, unit, postcode,
        COALESCE(TRY_CAST(regexp_extract(UPPER(TRIM(COALESCE(unit, ''))), '^[A-D][\./\-_]?([1-9][0-2][0-9])$', 1) AS INTEGER), TRY_CAST(regexp_replace(TRIM(COALESCE(unit, '')), '^0+', '') AS INTEGER)) AS u_int,
        COALESCE(TRY_CAST(regexp_extract(UPPER(TRIM(COALESCE(unit, ''))), '(?:^|RC)\s*\+\s*([1-9]|1[0-9]|2[0-5])(?:E|ER|EME|AV|AR|D|G)?$', 1) AS INTEGER), TRY_CAST(regexp_extract(UPPER(TRIM(COALESCE(unit, ''))), '^0*([1-9]|1[0-9]|2[0-5])(?:[\./\-_][0-9A-Z]+|AV|AR|E|ER|EME|[A-H])$', 1) AS INTEGER)) AS u_pfx_floor
    FROM tmp_addr_magnet_links WHERE building_id IS NOT NULL AND NOT regexp_matches(UPPER(TRIM(COALESCE(unit, ''))), '^B(?:T|TE|OITE)?[\./\-_ ]*[0-9]+$')
), bosa_agg AS (SELECT building_id, COUNT(*)::INTEGER AS n_addrs, COUNT(DISTINCT unit) FILTER (WHERE unit IS NOT NULL AND unit != '')::INTEGER AS n_units,
        FIRST(street_fr) AS bosa_st_fr, FIRST(street_nl) AS bosa_st_nl, FIRST(house_number) AS bosa_num, FIRST(unit) FILTER (WHERE unit IS NOT NULL) AS bosa_unit, FIRST(postcode) AS bosa_pc,
        MAX(FLOOR(u_int / 100.0)) FILTER (WHERE u_int BETWEEN 101 AND 2529 AND (u_int % 100) BETWEEN 1 AND 29)::DOUBLE AS max_hundred_floor,
        COUNT(DISTINCT unit) FILTER (WHERE u_int BETWEEN 101 AND 2529 AND (u_int % 100) BETWEEN 1 AND 29)::INTEGER AS n_hundred_units,
        MAX(u_pfx_floor) FILTER (WHERE u_pfx_floor BETWEEN 1 AND 25)::DOUBLE AS max_pfx_floor
    FROM bosa_parsed GROUP BY 1
), poi_imp AS (SELECT building_id, FIRST(primary_cat ORDER BY dist_facade_m ASC) AS poi_cls,
        FIRST(CASE WHEN primary_cat IN ('place_of_learning', 'elementary_school', 'middle_school', 'high_school', 'college_university', 'preschool', 'education', 'specialty_school') THEN 'education' WHEN primary_cat IN ('hospital', 'pharmacy', 'pharmacy_and_drug_store', 'doctors_office', 'dental_clinic', 'health_care', 'outpatient_care_facility', 'specialized_health_care') THEN 'medical' WHEN primary_cat LIKE '%_place_of_worship' THEN 'religious' WHEN primary_cat IN ('government_office', 'post_office', 'library', 'museum', 'cultural_center', 'community_center') THEN 'civic' WHEN primary_cat IN ('sport_or_fitness_facility', 'gym', 'fitness_studio', 'theatre_venue', 'stadium_arena', 'swimming_pool') THEN 'entertainment' WHEN primary_cat IN ('train_station', 'metro_station', 'bus_station', 'parking') THEN 'transportation' ELSE 'commercial' END ORDER BY dist_facade_m ASC) AS poi_sub,
        FIRST(street_fr) FILTER (WHERE street_fr IS NOT NULL) AS poi_st_fr, FIRST(street_nl) FILTER (WHERE street_nl IS NOT NULL) AS poi_st_nl, FIRST(house_number) FILTER (WHERE house_number IS NOT NULL) AS poi_num, FIRST(postcode) FILTER (WHERE postcode IS NOT NULL) AS poi_pc
    FROM tmp_poi_magnet_links WHERE building_id IS NOT NULL GROUP BY 1
), base_3d AS (SELECT b.entity_id, b.has_name, b.name_fr, b.name_nl, b.h3_r9, b.area_2d_m2,
        CASE WHEN b.raw_subtype NOT IN ('unclassified', '<NULL>', '') THEN b.raw_subtype WHEN pi.poi_sub IS NOT NULL THEN pi.poi_sub WHEN COALESCE(ba.n_addrs, 0) > 0 THEN 'residential' ELSE 'unclassified' END AS primary_cat,
        CASE WHEN b.raw_class NOT IN ('unclassified', '<NULL>', '') THEN b.raw_class WHEN pi.poi_cls IS NOT NULL THEN pi.poi_cls WHEN COALESCE(ba.n_addrs, 0) > 0 AND COALESCE(ba.n_units, 0) >= 2 THEN 'apartments' WHEN COALESCE(ba.n_addrs, 0) > 0 THEN 'house' ELSE 'unclassified' END AS secondary_cat,
        COALESCE(ba.n_addrs, 0) AS n_addrs, COALESCE(ba.n_units, 0) AS n_units, COALESCE(ba.bosa_st_fr, pi.poi_st_fr) AS bosa_street_fr, COALESCE(ba.bosa_st_nl, pi.poi_st_nl) AS bosa_street_nl, COALESCE(ba.bosa_num, pi.poi_num) AS bosa_number, ba.bosa_unit, COALESCE(ba.bosa_pc, pi.poi_pc) AS bosa_postcode,
        CASE WHEN ba.n_hundred_units >= 2 AND ba.max_hundred_floor IS NOT NULL THEN LEAST(25.0, ba.max_hundred_floor + 1.0) WHEN ba.max_pfx_floor IS NOT NULL THEN LEAST(25.0, ba.max_pfx_floor + 1.0) ELSE NULL END AS unit_decoded_floors,
        LEAST(12.0, GREATEST(2.0, CEIL(COALESCE(ba.n_units, 0) / GREATEST(1.5, b.area_2d_m2 / {gross_area_per_unit_m2})))) AS density_est_floors, b.raw_floors, b.raw_height_m
    FROM tmp_master_buildings b LEFT JOIN bosa_agg ba ON b.entity_id = ba.building_id LEFT JOIN poi_imp pi ON b.entity_id = pi.building_id
)
SELECT *, COALESCE(CAST(raw_floors AS DOUBLE), ROUND(CAST(raw_height_m AS DOUBLE) / {default_floor_height_m}), unit_decoded_floors, CASE WHEN n_units >= 2 THEN density_est_floors WHEN n_addrs >= 3 THEN LEAST(6.0, GREATEST(2.0, CEIL(n_addrs / GREATEST(1.5, area_2d_m2 / {gross_area_per_unit_m2})))) WHEN primary_cat IN ('commercial', 'education', 'medical', 'civic') THEN 3.0 ELSE 2.0 END)::DOUBLE AS est_floors,
    CASE WHEN raw_height_m IS NOT NULL OR raw_floors IS NOT NULL THEN 1.0 WHEN unit_decoded_floors IS NOT NULL THEN 0.95 WHEN n_units >= 2 OR n_addrs >= 3 THEN 0.80 ELSE 0.35 END::DOUBLE AS bld_3d_conf
FROM base_3d;
CREATE OR REPLACE TEMP TABLE tmp_daas_morpho_res9 AS
SELECT h3_r9 AS h3_res9, LEAST(1.0, ROUND(SUM(area_2d_m2) / {h3_res9_avg_area_m2}, 4))::DOUBLE AS built_coverage_2d,
    ROUND(SUM(area_2d_m2 * est_floors) / {h3_res9_avg_area_m2}, 4)::DOUBLE AS floor_area_ratio_3d,
    ROUND(COALESCE(STDDEV_POP(est_floors * {default_floor_height_m}) / NULLIF(AVG(est_floors * {default_floor_height_m}), 0.0), 0.0), 4)::DOUBLE AS height_harmony_cv,
    ROUND(COALESCE(SUM(area_2d_m2 * est_floors) FILTER (WHERE primary_cat = 'residential') / NULLIF(SUM(area_2d_m2 * est_floors), 0.0), 0.0), 4)::DOUBLE AS residential_purity_3d,
    ROUND(COALESCE(SUM(area_2d_m2 * bld_3d_conf) / NULLIF(SUM(area_2d_m2), 0.0), 0.35), 4)::DOUBLE AS conf_3d_morpho
FROM tmp_bld_3d_enriched GROUP BY h3_r9;
CREATE OR REPLACE TEMP TABLE tmp_daas_road_canopy_res9 AS
WITH segs AS (
    SELECT h3_cell AS h3_res9, COALESCE(CAST(misc.class AS VARCHAR), 'unclassified') AS road_class, ST_Length(geometry) AS seg_len_m,
        COALESCE({speed_expr}, {default_speed_case_sql})::INTEGER AS eff_spd, COALESCE({cobble_expr}, FALSE) AS is_cobble, (0.5 * CAST({has_surf_expr} AS INT) + 0.5 * CAST({has_spd_expr} AS INT)) AS tag_conf
    FROM {road_src_expr} WHERE geometry IS NOT NULL AND COALESCE(CAST(misc.class AS VARCHAR), '') NOT IN ('service')
),
road_r9 AS (
    SELECT h3_res9, ROUND(COALESCE(SUM(seg_len_m) FILTER (WHERE road_class IN ('residential', 'living_street', 'pedestrian') OR eff_spd <= 30) / NULLIF(SUM(seg_len_m), 0.0), 0.0), 4) AS calm_street_ratio,
        ROUND(COALESCE(SUM(seg_len_m * CASE WHEN road_class IN ('pedestrian', 'living_street') THEN 1.0 WHEN road_class = 'residential' AND eff_spd <= 30 THEN 1.2 WHEN road_class = 'tertiary' AND eff_spd <= 30 THEN 2.0 WHEN road_class IN ('secondary', 'tertiary') THEN 2.8 WHEN road_class = 'primary' THEN 3.5 WHEN road_class IN ('motorway', 'trunk') OR eff_spd >= 70 THEN 4.0 ELSE 2.0 END) / NULLIF(SUM(seg_len_m), 0.0), 2.0), 3) AS traffic_stress_index,
        ROUND(COALESCE(SUM(seg_len_m) FILTER (WHERE is_cobble) / NULLIF(SUM(seg_len_m), 0.0), 0.0), 4) AS cobblestone_ratio, ROUND(COALESCE(SUM(seg_len_m * tag_conf) / NULLIF(SUM(seg_len_m), 0.0), 0.5), 4) AS conf_road_attrs
    FROM segs GROUP BY h3_res9
),
dead_ends AS ({dead_end_cte_sql}),
canopy AS (SELECT h3_r9 AS h3_res9, LEAST(1.0, ROUND(SUM(LEAST(area_m2, {h3_res9_avg_area_m2})) / {h3_res9_avg_area_m2}, 4)) AS true_canopy_ratio FROM tmp_master_lu WHERE primary_cat IN ('park', 'recreation', 'protected', 'green_space_unnamed') GROUP BY 1)
SELECT r.h3_res9, r.calm_street_ratio, r.traffic_stress_index, COALESCE(d.dead_end_node_ratio, 0.0)::DOUBLE AS dead_end_node_ratio, r.cobblestone_ratio, COALESCE(c.true_canopy_ratio, 0.0)::DOUBLE AS true_canopy_ratio, r.conf_road_attrs
FROM road_r9 r LEFT JOIN dead_ends d ON r.h3_res9 = d.h3_res9 LEFT JOIN canopy c ON r.h3_res9 = c.h3_res9;
CREATE OR REPLACE TEMP TABLE tmp_daas_nuisance_res12 AS
WITH r8_grid AS (SELECT DISTINCT h3_res8, unnest(h3_grid_disk_udf(h3_res8, 3))::BIGINT AS nbr_r8 FROM tmp_road_magnets WHERE h3_res8 > 0),
mw_r8 AS (SELECT h3_to_parent_macro(h3_cell, 8) AS r8, ST_Union_Agg(geometry) AS g FROM {hw_road_expr} WHERE CAST(misc.class AS VARCHAR) IN ('motorway', 'trunk') GROUP BY 1),
pr_r8 AS (SELECT h3_to_parent_macro(h3_cell, 8) AS r8, ST_Union_Agg(geometry) AS g FROM {hw_road_expr} WHERE CAST(misc.class AS VARCHAR) = 'primary' GROUP BY 1),
rl_r8 AS (SELECT h3_to_parent_macro(h3_cell, 8) AS r8, ST_Union_Agg(geometry) AS g FROM {flt_route_expr} WHERE CAST(misc.route_type AS VARCHAR) IN ('2', 'route_rail', 'rail') GROUP BY 1),
tr_r8 AS (SELECT h3_to_parent_macro(h3_cell, 8) AS r8, ST_Union_Agg(geometry) AS g FROM {flt_route_expr} WHERE CAST(misc.route_type AS VARCHAR) IN ('0', 'route_tram', 'tram') GROUP BY 1),
bu_r8 AS (SELECT h3_to_parent_macro(h3_cell, 8) AS r8, ST_Union_Agg(geometry) AS g FROM {flt_route_expr} WHERE CAST(misc.route_type AS VARCHAR) IN ('3', 'route_bus', 'bus') GROUP BY 1),
in_r8 AS (SELECT h3_to_parent_macro(h3_r9, 8) AS r8, ST_Union_Agg(geometry) AS g FROM tmp_master_buildings WHERE raw_subtype = 'industrial' GROUP BY 1),
nl_r8 AS (SELECT m.h3_res8 AS r8, ST_Union_Agg(ST_Point(m.x_3812, m.y_3812)) AS g FROM tmp_poi_magnet_links p JOIN tmp_road_magnets m ON p.h3_res12 = m.h3_res12 WHERE p.primary_cat IN ('bar', 'pub', 'nightclub', 'fast_food_restaurant') GROUP BY 1),
local_u AS (
    SELECT g.h3_res8, ST_Union_Agg(mw.g) AS g_mw, ST_Union_Agg(pr.g) AS g_pr, ST_Union_Agg(rl.g) AS g_rl, ST_Union_Agg(tr.g) AS g_tr, ST_Union_Agg(bu.g) AS g_bu, ST_Union_Agg(ib.g) AS g_in, ST_Union_Agg(nl.g) AS g_nl
    FROM r8_grid g LEFT JOIN mw_r8 mw ON g.nbr_r8 = mw.r8 LEFT JOIN pr_r8 pr ON g.nbr_r8 = pr.r8 LEFT JOIN rl_r8 rl ON g.nbr_r8 = rl.r8 LEFT JOIN tr_r8 tr ON g.nbr_r8 = tr.r8 LEFT JOIN bu_r8 bu ON g.nbr_r8 = bu.r8 LEFT JOIN in_r8 ib ON g.nbr_r8 = ib.r8 LEFT JOIN nl_r8 nl ON g.nbr_r8 = nl.r8 GROUP BY 1
)
SELECT m.h3_res12,
    ROUND(COALESCE(CASE WHEN u.g_mw IS NOT NULL AND NOT ST_IsEmpty(u.g_mw) THEN LEAST({fb_mw}, ST_Distance(m.pt_0d_3812, u.g_mw)) END, {fb_mw}), 1)::DOUBLE AS dist_motorway_track_m,
    ROUND(COALESCE(CASE WHEN u.g_pr IS NOT NULL AND NOT ST_IsEmpty(u.g_pr) THEN LEAST({fb_pr}, ST_Distance(m.pt_0d_3812, u.g_pr)) END, {fb_pr}), 1)::DOUBLE AS dist_primary_track_m,
    ROUND(COALESCE(CASE WHEN u.g_rl IS NOT NULL AND NOT ST_IsEmpty(u.g_rl) THEN LEAST({fb_rl}, ST_Distance(m.pt_0d_3812, u.g_rl)) END, {fb_rl}), 1)::DOUBLE AS dist_rail_track_m,
    ROUND(COALESCE(CASE WHEN u.g_tr IS NOT NULL AND NOT ST_IsEmpty(u.g_tr) THEN LEAST({fb_tr}, ST_Distance(m.pt_0d_3812, u.g_tr)) END, {fb_tr}), 1)::DOUBLE AS dist_tram_track_m,
    ROUND(COALESCE(CASE WHEN u.g_bu IS NOT NULL AND NOT ST_IsEmpty(u.g_bu) THEN LEAST({fb_bu}, ST_Distance(m.pt_0d_3812, u.g_bu)) END, {fb_bu}), 1)::DOUBLE AS dist_bus_route_m,
    ROUND(COALESCE(CASE WHEN u.g_in IS NOT NULL AND NOT ST_IsEmpty(u.g_in) THEN LEAST({fb_in}, ST_Distance(m.pt_0d_3812, u.g_in)) END, {fb_in}), 1)::DOUBLE AS dist_industrial_m,
    ROUND(COALESCE(CASE WHEN u.g_nl IS NOT NULL AND NOT ST_IsEmpty(u.g_nl) THEN LEAST({fb_nl}, ST_Distance(m.pt_0d_3812, u.g_nl)) END, {fb_nl}), 1)::DOUBLE AS dist_nightlife_m
FROM tmp_road_magnets m LEFT JOIN local_u u ON m.h3_res8 = u.h3_res8;
CREATE OR REPLACE TABLE {out_div_lookup_table} AS
SELECT div_hash_id::BIGINT AS div_hash_id, FIRST(l1_id)::VARCHAR AS l1_id, FIRST(country_fr)::VARCHAR AS country_fr, FIRST(country_nl)::VARCHAR AS country_nl,
    FIRST(l2_id)::VARCHAR AS l2_id, FIRST(region_fr)::VARCHAR AS region_fr, FIRST(region_nl)::VARCHAR AS region_nl, FIRST(l3_id)::VARCHAR AS l3_id, FIRST(admin_fr)::VARCHAR AS admin_fr, FIRST(admin_nl)::VARCHAR AS admin_nl,
    FIRST(l4_id)::VARCHAR AS l4_id, FIRST(locality_fr)::VARCHAR AS locality_fr, FIRST(locality_nl)::VARCHAR AS locality_nl, FIRST(l5_id)::VARCHAR AS l5_id, FIRST(neighborhood_fr)::VARCHAR AS neighborhood_fr, FIRST(neighborhood_nl)::VARCHAR AS neighborhood_nl,
    COUNT(*)::INTEGER AS magnets_and_cells_cnt
FROM tmp_point_divisions WHERE div_hash_id IS NOT NULL GROUP BY div_hash_id ORDER BY div_hash_id;
