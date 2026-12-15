-- core/sql/exp_build_canonical_packs/02_export_blocks.sql
-- [REG-EXP-01] [GLOBAL-ARC-36] [GLOBAL-ARC-45] [GLOBAL-ARC-50] 10 Stage 10 canonical pack views (strict INT32/INT64/FLOAT/DOUBLE/BOOLEAN/VARCHAR, 0 WKB).

CREATE OR REPLACE TEMP VIEW {out_pack_spine} AS
SELECT s.h3_res12, s.h3_res12_hex, s.h3_res9, s.h3_res8, s.lat, s.lon, s.country_iso2, s.language_zone, s.region_scope, s.region_name, s.admin_province_name, s.municipality_name, s.district_name, s.postcode, s.street_name, s.is_xborder_local, s.is_xborder_rail_hub, s.data_confidence_score, s.conf_3d_morpho, s.conf_road_attrs, s.qa_status_code
FROM tmp_exp_spine_qa s;

CREATE OR REPLACE TEMP VIEW {out_pack_local} AS
SELECT
    s.h3_res12::BIGINT AS h3_res12, s.country_iso2::VARCHAR AS country_iso2, s.municipality_name::VARCHAR AS municipality_name, s.street_name::VARCHAR AS street_name, m.road_class::VARCHAR AS road_class, m.road_subclass::VARCHAR AS road_subclass, CAST(m.max_speed_kmh AS INTEGER) AS max_speed_kmh, CAST(m.crossroad_segments_cnt AS INTEGER) AS crossroad_segments_cnt,
    m.is_cobblestone_seg::BOOLEAN AS is_cobblestone_seg, CAST(m.n_buildings AS INTEGER) AS n_buildings, CAST(m.n_addresses AS INTEGER) AS n_addresses, CAST(m.n_bosa_units AS INTEGER) AS n_bosa_units, CAST(ROUND(m.verticality_ratio, 4) AS FLOAT) AS verticality_ratio,
    CAST(m.n_land_uses AS INTEGER) AS n_land_uses, CAST(ROUND(m.built_coverage_2d, 4) AS FLOAT) AS built_coverage_2d, CAST(ROUND(m.floor_area_ratio_3d, 4) AS FLOAT) AS floor_area_ratio_3d, CAST(ROUND(m.height_harmony_cv, 4) AS FLOAT) AS height_harmony_cv, CAST(ROUND(m.residential_purity_3d, 4) AS FLOAT) AS residential_purity_3d,
    CAST(ROUND(m.calm_street_ratio, 4) AS FLOAT) AS calm_street_ratio, CAST(ROUND(m.traffic_stress_index, 4) AS FLOAT) AS traffic_stress_index, CAST(ROUND(m.dead_end_node_ratio, 4) AS FLOAT) AS dead_end_node_ratio, CAST(ROUND(m.cobblestone_ratio, 4) AS FLOAT) AS cobblestone_ratio, CAST(ROUND(m.true_canopy_ratio, 4) AS FLOAT) AS true_canopy_ratio,
    CAST(w.bld_residential__house_local_count AS INTEGER) AS local_house_cnt, CAST(w.bld_residential__apartments_local_count AS INTEGER) AS local_apartments_cnt, CAST(w.bld_industrial__industrial_local_count AS INTEGER) AS local_industrial_cnt, om.flow_direction::VARCHAR AS road_flow_direction, CAST(ROUND(om.d_orig_offset_m) AS INTEGER) AS routing_anchor_offset_m,
    CAST(ROUND(m.dist_motorway_track_m) AS INTEGER) AS dist_motorway_track_m, CAST(ROUND(m.dist_primary_track_m) AS INTEGER) AS dist_primary_track_m, CAST(ROUND(m.dist_rail_track_m) AS INTEGER) AS dist_rail_track_m, CAST(ROUND(m.dist_tram_track_m) AS INTEGER) AS dist_tram_track_m, CAST(ROUND(m.dist_bus_route_m) AS INTEGER) AS dist_bus_route_m,
    CAST(ROUND(m.dist_industrial_m) AS INTEGER) AS dist_industrial_m, CAST(ROUND(m.dist_nightlife_m) AS INTEGER) AS dist_nightlife_m, CAST(ROUND(m.dist_park_perim_m) AS INTEGER) AS dist_park_perim_m, CAST(ROUND(m.dist_campus_perim_m) AS INTEGER) AS dist_campus_perim_m, CAST(ROUND(m.dist_aerodrome_perim_m) AS INTEGER) AS dist_aerodrome_perim_m,
    CAST(ROUND(t.circuity_walk, 4) AS FLOAT) AS walk_circuity_ratio, CAST(ROUND(t.barrier_ratio_park_walk, 4) AS FLOAT) AS barrier_park_walk_ratio, CAST(ROUND(t.barrier_ratio_campus_walk, 4) AS FLOAT) AS barrier_campus_walk_ratio, CAST(ROUND(t.quiet_motorway_access_ratio, 4) AS FLOAT) AS quiet_motorway_access_ratio, CAST(ROUND(t.quiet_primary_access_ratio, 4) AS FLOAT) AS quiet_primary_access_ratio
FROM tmp_exp_spine_qa s
LEFT JOIN {magnet_index_expr} m ON s.h3_res12 = m.h3_res12
LEFT JOIN {wide_count_expr} w ON s.h3_res12 = w.h3_res12
LEFT JOIN {origin_map_expr} om ON s.h3_res12 = om.h3_res12
LEFT JOIN {tt_matrix_expr} t ON s.h3_res12 = t.h3_res12;

CREATE OR REPLACE TEMP VIEW {out_pack_magnets_bool} AS
SELECT s.h3_res12::BIGINT AS h3_res12, s.country_iso2::VARCHAR AS country_iso2, s.municipality_name::VARCHAR AS municipality_name, s.street_name::VARCHAR AS street_name, b.is_macro_cat_education_10m_pedestrian::BOOLEAN AS has_cat_education_10m_ped, b.is_macro_cat_grocery_10m_pedestrian::BOOLEAN AS has_cat_grocery_10m_ped, b.is_macro_cat_healthcare_10m_pedestrian::BOOLEAN AS has_cat_healthcare_10m_ped, b.is_macro_cat_park_10m_pedestrian::BOOLEAN AS has_cat_park_10m_ped, b.is_macro_cat_quarter_commercial_10m_pedestrian::BOOLEAN AS has_cat_quarter_commercial_10m_ped, b.is_macro_cat_restaurant_all_10m_pedestrian::BOOLEAN AS has_cat_restaurant_10m_ped, b.is_macro_cat_highway_access_10m_auto::BOOLEAN AS has_cat_highway_access_10m_auto
FROM tmp_exp_spine_qa s LEFT JOIN {wide_bool_expr} b ON s.h3_res12 = b.h3_res12;

CREATE OR REPLACE TEMP VIEW {out_pack_magnets_pro} AS
SELECT
    s.h3_res12::BIGINT AS h3_res12, s.country_iso2::VARCHAR AS country_iso2, s.municipality_name::VARCHAR AS municipality_name, s.street_name::VARCHAR AS street_name, CAST(m.n_pois AS INTEGER) AS local_poi_cnt, CAST(ROUND(m.poi_shannon_entropy, 4) AS FLOAT) AS poi_shannon_entropy, CAST(ROUND(m.independent_poi_ratio, 4) AS FLOAT) AS independent_poi_ratio, CAST(ROUND(m.affluence_brand_score, 4) AS FLOAT) AS brand_affluence_score,
    CAST(ROUND(m.day_vs_night_ratio, 4) AS FLOAT) AS day_vs_night_poi_ratio, CAST(ROUND(m.med_specialist_ratio, 4) AS FLOAT) AS medical_specialist_ratio, CAST(ROUND(m.local_gradient_k3, 4) AS FLOAT) AS affluence_gradient_k3, CAST(ROUND(t.gravity_food_walk, 4) AS FLOAT) AS food_walk_gravity_index,
    CAST(w.macro_cat_education_10m_pedestrian_count AS INTEGER) AS cat_education_10m_ped_cnt, CAST(w.macro_cat_education_15m_transit_count AS INTEGER) AS cat_education_15m_tc_cnt, CAST(w.macro_cat_grocery_10m_pedestrian_count AS INTEGER) AS cat_grocery_10m_ped_cnt, CAST(w.macro_cat_grocery_15m_transit_count AS INTEGER) AS cat_grocery_15m_tc_cnt,
    CAST(w.macro_cat_healthcare_10m_pedestrian_count AS INTEGER) AS cat_healthcare_10m_ped_cnt, CAST(w.macro_cat_healthcare_15m_transit_count AS INTEGER) AS cat_healthcare_15m_tc_cnt, CAST(w.macro_cat_park_10m_pedestrian_count AS INTEGER) AS cat_park_10m_ped_cnt, CAST(w.macro_cat_park_15m_transit_count AS INTEGER) AS cat_park_15m_tc_cnt,
    CAST(w.macro_cat_quarter_commercial_10m_pedestrian_count AS INTEGER) AS cat_quarter_commercial_10m_ped_cnt, CAST(w.macro_cat_quarter_commercial_10m_bicycle_count AS INTEGER) AS cat_quarter_commercial_10m_bike_cnt, CAST(w.macro_cat_restaurant_all_10m_pedestrian_count AS INTEGER) AS cat_restaurant_10m_ped_cnt, CAST(w.macro_cat_restaurant_all_10m_bicycle_count AS INTEGER) AS cat_restaurant_10m_bike_cnt,
    CAST(w.macro_cat_highway_access_10m_auto_count AS INTEGER) AS cat_highway_access_10m_auto_cnt, CAST(w.macro_cat_highway_access_30m_auto_count AS INTEGER) AS cat_highway_access_30m_auto_cnt
FROM tmp_exp_spine_qa s
LEFT JOIN {magnet_index_expr} m ON s.h3_res12 = m.h3_res12
LEFT JOIN {tt_matrix_expr} t ON s.h3_res12 = t.h3_res12
LEFT JOIN {wide_count_expr} w ON s.h3_res12 = w.h3_res12;

CREATE OR REPLACE TEMP VIEW {out_pack_magnets_ent} AS
SELECT p.*, CAST(w.poi_pharmacy_and_drug_store__pharmacy_10m_pedestrian_count AS INTEGER) AS poi_pharmacy_10m_ped_cnt, CAST(w.poi_food_and_beverage_store__grocery_store_10m_pedestrian_count AS INTEGER) AS poi_grocery_store_10m_ped_cnt, CAST(w.poi_hospital__hospital_15m_auto_count AS INTEGER) AS poi_hospital_15m_auto_cnt, CAST(w.bld_education__school_10m_pedestrian_count AS INTEGER) AS bld_education_school_10m_ped_cnt, CAST(w.highway_motorway_onramp_10m_auto_count AS INTEGER) AS highway_motorway_onramp_10m_auto_cnt
FROM {out_pack_magnets_pro} p LEFT JOIN {wide_count_expr} w ON p.h3_res12 = w.h3_res12;

CREATE OR REPLACE TEMP VIEW {out_pack_poles_hierarchy} AS
SELECT
    s.h3_res12::BIGINT AS h3_res12, s.country_iso2::VARCHAR AS country_iso2, s.municipality_name::VARCHAR AS municipality_name, s.street_name::VARCHAR AS street_name, CAST(ROUND(p.score_n1_retail_loco, 4) AS FLOAT) AS gravity_n1_retail_score, CAST(ROUND(p.score_n1_transit_loco, 4) AS FLOAT) AS gravity_n1_transit_score, CAST(ROUND(p.score_n2_commercial_loco, 4) AS FLOAT) AS gravity_n2_commercial_score, CAST(ROUND(p.score_n2_health_loco, 4) AS FLOAT) AS gravity_n2_health_score,
    CAST(ROUND(p.score_n2_leisure_loco, 4) AS FLOAT) AS gravity_n2_leisure_score, CAST(ROUND(p.score_n3_core_loco, 4) AS FLOAT) AS gravity_n3_urban_core_score, CAST(ROUND(p.gravity_scale_ratio_n1_n2, 4) AS FLOAT) AS gravity_scale_n1_n2_ratio, CAST(ROUND(p.gravity_scale_ratio_n2_n3, 4) AS FLOAT) AS gravity_scale_n2_n3_ratio,
    CAST(t.tt1_n1_retail_daily_walk_s AS INTEGER) AS tt1_n1_retail_daily_walk_s, CAST(t.tt1_n1_transit_hub_walk_s AS INTEGER) AS tt1_n1_transit_hub_walk_s, CAST(t.tt1_n2_quarter_comm_walk_s AS INTEGER) AS tt1_n2_quarter_comm_walk_s, CAST(t.tt1_n2_quarter_comm_bike_s AS INTEGER) AS tt1_n2_quarter_comm_bike_s,
    CAST(t.tt1_n2_quarter_comm_auto_s AS INTEGER) AS tt1_n2_quarter_comm_auto_s, CAST(t.tt1_n2_health_local_walk_s AS INTEGER) AS tt1_n2_health_local_walk_s, CAST(t.tt1_n2_leisure_green_walk_s AS INTEGER) AS tt1_n2_leisure_green_walk_s, CAST(t.tt1_n3_urban_core_auto_s AS INTEGER) AS tt1_n3_urban_core_auto_s,
    CAST(t.tt1_n3_urban_core_bike_s AS INTEGER) AS tt1_n3_urban_core_bike_s, CAST(t.tt1_n3_urban_core_transit_s AS INTEGER) AS tt1_n3_urban_core_transit_s, CAST(ROUND(t.barrier_ratio_n1_retail_walk, 4) AS FLOAT) AS barrier_n1_retail_walk_ratio, CAST(ROUND(t.barrier_ratio_n2_quarter_walk, 4) AS FLOAT) AS barrier_n2_quarter_walk_ratio,
    CAST(ROUND(t.modal_tc_vs_auto_n3_urban_core, 4) AS FLOAT) AS modal_tc_vs_auto_n3_ratio, CAST(ROUND(t.modal_bike_vs_auto_n3_urban_core, 4) AS FLOAT) AS modal_bike_vs_auto_n3_ratio, b.is_macro_cat_urban_core_30m_transit::BOOLEAN AS has_cat_urban_core_30m_tc, CAST(w.macro_cat_urban_core_30m_transit_count AS INTEGER) AS cat_urban_core_30m_tc_cnt,
    CAST(w.macro_cat_urban_core_15m_auto_count AS INTEGER) AS cat_urban_core_15m_auto_cnt, CAST(w.nms_n1_retail_daily_10m_pedestrian_count AS INTEGER) AS pole_n1_retail_10m_ped_cnt, CAST(w.nms_n2_quarter_commercial_10m_bicycle_count AS INTEGER) AS pole_n2_commercial_10m_bike_cnt, CAST(w.nms_n3_urban_core_hub_30m_transit_count AS INTEGER) AS pole_n3_urban_core_30m_tc_cnt,
    CAST(ROUND(p.score_n1_retail_raw, 4) AS FLOAT) AS score_n1_retail_raw, CAST(ROUND(p.score_n1_retail_aff, 4) AS FLOAT) AS score_n1_retail_aff, CAST(ROUND(p.score_n2_commercial_raw, 4) AS FLOAT) AS score_n2_commercial_raw, CAST(ROUND(p.score_n2_commercial_aff, 4) AS FLOAT) AS score_n2_commercial_aff, CAST(ROUND(p.score_n3_core_raw, 4) AS FLOAT) AS score_n3_core_raw, CAST(ROUND(p.score_n3_core_aff, 4) AS FLOAT) AS score_n3_core_aff
FROM tmp_exp_spine_qa s
LEFT JOIN {pyramid_scores_expr} p ON s.h3_res12 = p.h3_res12
LEFT JOIN {tt_matrix_expr} t ON s.h3_res12 = t.h3_res12
LEFT JOIN {wide_bool_expr} b ON s.h3_res12 = b.h3_res12
LEFT JOIN {wide_count_expr} w ON s.h3_res12 = w.h3_res12;

CREATE OR REPLACE TEMP TABLE tmp_exp_poles_src AS
WITH r9_admin AS (
    SELECT h3_res9, MODE(country_iso2 ORDER BY country_iso2 ASC)::VARCHAR AS country_iso2, MODE(municipality_name ORDER BY municipality_name ASC)::VARCHAR AS municipality_name
    FROM tmp_exp_spine_qa WHERE country_iso2 <> 'UNKNOWN' GROUP BY 1
)
SELECT ep.pole_id::VARCHAR AS pole_id, COALESCE(ra.country_iso2, 'UNKNOWN')::VARCHAR AS country_iso2, ra.municipality_name::VARCHAR AS municipality_name, ep.pole_stratum_slug::VARCHAR AS pole_stratum_slug, ep.level_id::VARCHAR AS pole_level_id, ep.elected_cell_h3::BIGINT AS pole_elected_h3, CAST(ep.elected_h3_res AS INTEGER) AS pole_elected_h3_res, ep.selection_regime::VARCHAR AS pole_selection_regime, CAST(ROUND(ep.r3_score_loco, 4) AS DOUBLE) AS pole_gravity_loco_score, CAST(ep.entity_count_in_ring3 AS INTEGER) AS pole_entity_ring3_cnt, ep.target_res11::BIGINT AS pole_target_res11, ep.target_res9::BIGINT AS pole_target_res9, ep.target_res8::BIGINT AS pole_target_res8, CAST(ep.lat AS FLOAT) AS pole_lat, CAST(ep.lon AS FLOAT) AS pole_lon, ep.x_3812::DOUBLE AS px, ep.y_3812::DOUBLE AS py
FROM {elected_poles_expr} ep LEFT JOIN r9_admin ra ON ep.target_res9 = ra.h3_res9;

CREATE OR REPLACE TEMP VIEW {out_poles_ref} AS
SELECT pole_id, country_iso2, municipality_name, pole_stratum_slug, pole_level_id, pole_elected_h3, pole_elected_h3_res, pole_selection_regime, pole_gravity_loco_score, pole_entity_ring3_cnt, pole_target_res11, pole_target_res9, pole_target_res8, pole_lat, pole_lon, FALSE::BOOLEAN AS is_external_halo_pole FROM tmp_exp_poles_src;

CREATE OR REPLACE TEMP VIEW {out_pack_gtfs_bool} AS
SELECT s.h3_res12::BIGINT AS h3_res12, s.country_iso2::VARCHAR AS country_iso2, s.municipality_name::VARCHAR AS municipality_name, s.street_name::VARCHAR AS street_name, m.has_tram::BOOLEAN AS has_local_tram_route, m.has_bus::BOOLEAN AS has_local_bus_route, b.is_macro_cat_public_transit_10m_pedestrian::BOOLEAN AS has_cat_public_transit_10m_ped
FROM tmp_exp_spine_qa s LEFT JOIN {magnet_index_expr} m ON s.h3_res12 = m.h3_res12 LEFT JOIN {wide_bool_expr} b ON s.h3_res12 = b.h3_res12;

CREATE OR REPLACE TEMP VIEW {out_pack_gtfs_mob} AS
SELECT
    s.h3_res12::BIGINT AS h3_res12, s.country_iso2::VARCHAR AS country_iso2, s.municipality_name::VARCHAR AS municipality_name, s.street_name::VARCHAR AS street_name, CAST(m.n_stops AS INTEGER) AS local_transit_stop_cnt, CAST(m.n_routes AS INTEGER) AS local_transit_route_cnt, m.has_tram::BOOLEAN AS has_local_tram_route, m.has_bus::BOOLEAN AS has_local_bus_route,
    CAST(w.macro_cat_public_transit_10m_pedestrian_count AS INTEGER) AS cat_public_transit_10m_ped_cnt, CAST(w.macro_cat_public_transit_30m_transit_count AS INTEGER) AS cat_public_transit_30m_tc_cnt, g.gtfs_metro_stops_10m_ped_cnt::INTEGER AS gtfs_metro_stops_10m_ped_cnt, g.gtfs_tram_stops_10m_ped_cnt::INTEGER AS gtfs_tram_stops_10m_ped_cnt, g.gtfs_rail_stops_15m_ped_cnt::INTEGER AS gtfs_rail_stops_15m_ped_cnt,
    g.gtfs_rail_stops_30m_auto_cnt::INTEGER AS gtfs_rail_stops_30m_auto_cnt, g.gtfs_bus_stops_10m_ped_cnt::INTEGER AS gtfs_bus_stops_10m_ped_cnt, g.gtfs_distinct_operators_10m_walk_cnt::INTEGER AS gtfs_distinct_operators_10m_walk_cnt, g.n_gtfs_tc::INTEGER AS gtfs_distinct_countries_tc_cnt, CAST(t.tt1_bus_stop_walk_s AS INTEGER) AS tt1_bus_stop_walk_s,
    CAST(t.tt1_tram_stop_walk_s AS INTEGER) AS tt1_tram_stop_walk_s, CAST(t.tt1_metro_stop_walk_s AS INTEGER) AS tt1_metro_stop_walk_s, CAST(t.tt1_sncb_rail_walk_s AS INTEGER) AS tt1_rail_station_walk_s, CAST(t.tt1_sncb_rail_bike_s AS INTEGER) AS tt1_rail_station_bike_s, CAST(t.tt1_sncb_rail_transit_s AS INTEGER) AS tt1_rail_station_transit_s,
    CAST(t.tt1_sncb_rail_auto_s AS INTEGER) AS tt1_rail_station_auto_s, CAST(t.tt2_sncb_rail_auto_s AS INTEGER) AS tt2_rail_station_auto_s, CAST(t.tt1_park_and_ride_auto_s AS INTEGER) AS tt1_park_and_ride_auto_s, CAST(t.tt1_ev_charging_walk_s AS INTEGER) AS tt1_ev_charging_walk_s, CAST(t.tt1_ev_charging_auto_s AS INTEGER) AS tt1_ev_charging_auto_s,
    CAST(t.tt1_gas_station_auto_s AS INTEGER) AS tt1_gas_station_auto_s, CAST(t.tt1_motorway_onramp_auto_s AS INTEGER) AS tt1_motorway_onramp_auto_s, CAST(t.tt1_primary_road_auto_s AS INTEGER) AS tt1_primary_road_auto_s, CAST(t.tt1_secondary_road_auto_s AS INTEGER) AS tt1_secondary_road_auto_s,
    CAST(ROUND(t.quiet_tram_access_ratio, 4) AS FLOAT) AS quiet_tram_access_ratio, CAST(ROUND(t.disp_ratio_sncb_auto, 4) AS FLOAT) AS disp_ratio_rail_station_auto, CAST(ROUND(t.modal_tc_vs_auto_sncb_rail, 4) AS FLOAT) AS modal_tc_vs_auto_rail_station, CAST(ROUND(t.tc_vs_car_ratio, 4) AS FLOAT) AS regional_tc_vs_car_ratio
FROM tmp_exp_spine_qa s
LEFT JOIN {magnet_index_expr} m ON s.h3_res12 = m.h3_res12
LEFT JOIN {wide_count_expr} w ON s.h3_res12 = w.h3_res12
LEFT JOIN tmp_exp_gtfs_reach g ON s.h3_res12 = g.h3_res12
LEFT JOIN {tt_matrix_expr} t ON s.h3_res12 = t.h3_res12;

CREATE OR REPLACE TEMP VIEW {out_pack_gtfs_full} AS
SELECT
    mob.*, CAST(t.tt1_park_walk_s AS INTEGER) AS tt1_park_walk_s, CAST(t.tt2_park_walk_s AS INTEGER) AS tt2_park_walk_s, CAST(t.delta_tt3_tt1_park_walk_s AS INTEGER) AS delta_tt3_tt1_park_walk_s, CAST(t.tt1_park_transit_s AS INTEGER) AS tt1_park_transit_s,
    CAST(t.tt1_supermarket_walk_s AS INTEGER) AS tt1_supermarket_walk_s, CAST(t.tt2_supermarket_walk_s AS INTEGER) AS tt2_supermarket_walk_s, CAST(t.tt1_supermarket_auto_s AS INTEGER) AS tt1_supermarket_auto_s, CAST(t.tt1_pharmacy_walk_s AS INTEGER) AS tt1_pharmacy_walk_s, CAST(t.tt2_pharmacy_walk_s AS INTEGER) AS tt2_pharmacy_walk_s,
    CAST(t.delta_tt3_tt1_pharmacy_walk_s AS INTEGER) AS delta_tt3_tt1_pharmacy_walk_s, CAST(t.tt1_edu_creche_walk_s AS INTEGER) AS tt1_edu_creche_walk_s, CAST(t.tt1_edu_primary_walk_s AS INTEGER) AS tt1_edu_primary_walk_s, CAST(t.tt2_edu_primary_walk_s AS INTEGER) AS tt2_edu_primary_walk_s, CAST(t.tt1_edu_secondary_transit_s AS INTEGER) AS tt1_edu_secondary_transit_s,
    CAST(t.tt1_edu_general_walk_s AS INTEGER) AS tt1_edu_general_walk_s, CAST(t.tt1_edu_higher_transit_s AS INTEGER) AS tt1_edu_higher_transit_s, CAST(t.tt1_town_hall_transit_s AS INTEGER) AS tt1_town_hall_transit_s, CAST(t.tt1_town_hall_auto_s AS INTEGER) AS tt1_town_hall_auto_s, CAST(t.tt1_hospital_transit_s AS INTEGER) AS tt1_hospital_transit_s,
    CAST(t.tt1_hospital_auto_s AS INTEGER) AS tt1_hospital_auto_s, CAST(t.tt2_hospital_auto_s AS INTEGER) AS tt2_hospital_auto_s, CAST(ROUND(t.disp_ratio_hospital_auto, 4) AS FLOAT) AS disp_ratio_hospital_auto, CAST(ROUND(t.disp_ratio_supermarket_walk, 4) AS FLOAT) AS disp_ratio_supermarket_walk, CAST(ROUND(t.disp_ratio_edu_primary_walk, 4) AS FLOAT) AS disp_ratio_edu_primary_walk, CAST(ROUND(t.modal_tc_vs_auto_hospital, 4) AS FLOAT) AS modal_tc_vs_auto_hospital
FROM {out_pack_gtfs_mob} mob LEFT JOIN {tt_matrix_expr} t ON mob.h3_res12 = t.h3_res12;
