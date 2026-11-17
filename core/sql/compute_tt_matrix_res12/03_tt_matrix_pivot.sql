-- core/sql/compute_tt_matrix_res12/03_tt_matrix_pivot.sql
-- VERSION ID: 03
-- [REG-VAL-05] & [GLOBAL-ARC-50] Pivots all 47 columns of res12_tt_matrix including barrier_ratio_park_walk & barrier_ratio_campus_walk.

CREATE OR REPLACE TEMP TABLE tmp_tt_pivot_aux AS
SELECT
    origin_res12 AS h3_res12,
    MAX(travel_time_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'park' AND rk = 1) AS pk_tt1,
    MAX(travel_time_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'park' AND rk = 2) AS pk_tt2,
    MAX(travel_time_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'park' AND rk = 3) AS pk_tt3,
    MAX(network_dist_m) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'park' AND rk = 1) AS d1_park_walk_m,
    FIRST(entity_label) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'park' AND rk = 1) AS nearest_park_label,
    MAX(travel_time_sec) FILTER (WHERE mode = 'transit' AND cat_key = 'park' AND rk = 1) AS pk_tc1,
    MAX(network_dist_m) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'campus' AND rk = 1) AS d1_campus_walk_m,
    MAX(travel_time_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'grocery' AND rk = 1) AS gr_tt1,
    MAX(travel_time_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'grocery' AND rk = 2) AS gr_tt2,
    MAX(travel_time_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'grocery' AND rk = 3) AS gr_tt3,
    MAX(travel_time_sec) FILTER (WHERE mode = 'transit' AND cat_key = 'grocery' AND rk = 1) AS gr_tc1,
    MAX(travel_time_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'pharmacy' AND rk = 1) AS ph_tt1,
    MAX(travel_time_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'pharmacy' AND rk = 2) AS ph_tt2,
    MAX(travel_time_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'pharmacy' AND rk = 3) AS ph_tt3,
    MAX(travel_time_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'tram_stop' AND rk = 1) AS tr_tt1,
    MAX(travel_time_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'tram_stop' AND rk = 2) AS tr_tt2,
    MAX(travel_time_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'tram_stop' AND rk = 3) AS tr_tt3,
    MAX(travel_time_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'bus_stop' AND rk = 1) AS bu_tt1,
    MAX(travel_time_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'bus_stop' AND rk = 2) AS bu_tt2,
    MAX(travel_time_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'bus_stop' AND rk = 3) AS bu_tt3,
    MAX(travel_time_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'sncb_rail' AND rk = 1) AS sn_wk1,
    MAX(travel_time_sec) FILTER (WHERE mode = 'bicycle' AND cat_key = 'sncb_rail' AND rk = 1) AS sn_bk1,
    MAX(travel_time_sec) FILTER (WHERE mode = 'transit' AND cat_key = 'sncb_rail' AND rk = 1) AS sn_tc1,
    MAX(travel_time_sec) FILTER (WHERE mode = 'auto' AND cat_key = 'sncb_rail' AND rk = 1) AS sn_au1,
    MAX(travel_time_sec) FILTER (WHERE mode = 'auto' AND cat_key = 'sncb_rail' AND rk = 2) AS sn_au2,
    MAX(travel_time_sec) FILTER (WHERE mode = 'transit' AND cat_key = 'town_hall' AND rk = 1) AS th_tc1,
    MAX(travel_time_sec) FILTER (WHERE mode = 'auto' AND cat_key = 'town_hall' AND rk = 1) AS th_au1,
    MAX(travel_time_sec) FILTER (WHERE mode = 'transit' AND cat_key = 'hospital' AND rk = 1) AS ho_tc1,
    MAX(travel_time_sec) FILTER (WHERE mode = 'auto' AND cat_key = 'hospital' AND rk = 1) AS ho_au1,
    MAX(travel_time_sec) FILTER (WHERE mode = 'auto' AND cat_key = 'hospital' AND rk = 2) AS ho_au2,
    MAX(travel_time_sec) FILTER (WHERE mode = 'auto' AND cat_key = 'motorway_onramp' AND rk = 1) AS mw_au1,
    MAX(travel_time_sec) FILTER (WHERE mode = 'auto' AND cat_key = 'primary_road' AND rk = 1) AS pr_au1,
    MAX(travel_time_sec) FILTER (WHERE mode = 'auto' AND cat_key = 'secondary_road' AND rk = 1) AS se_au1
FROM tmp_tt_entity_ranked
GROUP BY 1;

CREATE OR REPLACE TABLE {output_table_name} AS
WITH active_magnets AS (
    SELECT m.*
    FROM tmp_tt_road_magnets m
    WHERE m.h3_res12 IN (SELECT DISTINCT origin_res12 FROM tmp_tt_all_edges)
),
probes_dedup AS (
    SELECT parent_res9, MIN(tc_vs_car_ratio)::DOUBLE AS tc_vs_car_ratio
    FROM {probes_expr}
    GROUP BY 1
)
SELECT
    m.h3_res12::BIGINT AS h3_res12,
    m.h3_res9::BIGINT AS h3_res9,
    m.street_fr::VARCHAR AS street_fr,
    m.road_class::VARCHAR AS road_class,
    m.dist_to_parent_anchor_m::DOUBLE AS dist_to_parent_anchor_m,
    p.pk_tt1::SMALLINT AS tt1_park_walk_s,
    COALESCE(p.pk_tt2, p.pk_tt1)::SMALLINT AS tt2_park_walk_s,
    GREATEST(0, COALESCE(p.pk_tt3 - p.pk_tt1, p.pk_tt2 - p.pk_tt1, 0))::SMALLINT AS delta_tt3_tt1_park_walk_s,
    LEAST(p.pk_tt1, COALESCE(p.pk_tc1, p.pk_tt1))::SMALLINT AS tt1_park_transit_s,
    p.gr_tt1::SMALLINT AS tt1_grocery_walk_s,
    COALESCE(p.gr_tt2, p.gr_tt1)::SMALLINT AS tt2_grocery_walk_s,
    GREATEST(0, COALESCE(p.gr_tt3 - p.gr_tt1, p.gr_tt2 - p.gr_tt1, 0))::SMALLINT AS delta_tt3_tt1_grocery_walk_s,
    LEAST(p.gr_tt1, COALESCE(p.gr_tc1, p.gr_tt1))::SMALLINT AS tt1_grocery_transit_s,
    p.ph_tt1::SMALLINT AS tt1_pharmacy_walk_s,
    COALESCE(p.ph_tt2, p.ph_tt1)::SMALLINT AS tt2_pharmacy_walk_s,
    GREATEST(0, COALESCE(p.ph_tt3 - p.ph_tt1, p.ph_tt2 - p.ph_tt1, 0))::SMALLINT AS delta_tt3_tt1_pharmacy_walk_s,
    p.tr_tt1::SMALLINT AS tt1_tram_stop_walk_s,
    COALESCE(p.tr_tt2, p.tr_tt1)::SMALLINT AS tt2_tram_stop_walk_s,
    GREATEST(0, COALESCE(p.tr_tt3 - p.tr_tt1, p.tr_tt2 - p.tr_tt1, 0))::SMALLINT AS delta_tt3_tt1_tram_stop_walk_s,
    p.bu_tt1::SMALLINT AS tt1_bus_stop_walk_s,
    COALESCE(p.bu_tt2, p.bu_tt1)::SMALLINT AS tt2_bus_stop_walk_s,
    GREATEST(0, COALESCE(p.bu_tt3 - p.bu_tt1, p.bu_tt2 - p.bu_tt1, 0))::SMALLINT AS delta_tt3_tt1_bus_stop_walk_s,
    p.sn_wk1::SMALLINT AS tt1_sncb_rail_walk_s,
    COALESCE(p.sn_bk1, p.sn_wk1)::SMALLINT AS tt1_sncb_rail_bike_s,
    COALESCE(p.sn_tc1, p.sn_wk1)::SMALLINT AS tt1_sncb_rail_transit_s,
    COALESCE(p.sn_au1, p.sn_tc1)::SMALLINT AS tt1_sncb_rail_auto_s,
    COALESCE(p.sn_au2, p.sn_au1, p.sn_tc1)::SMALLINT AS tt2_sncb_rail_auto_s,
    COALESCE(p.th_tc1, p.th_au1)::SMALLINT AS tt1_town_hall_transit_s,
    COALESCE(p.th_au1, p.th_tc1)::SMALLINT AS tt1_town_hall_auto_s,
    COALESCE(p.ho_tc1, p.ho_au1)::SMALLINT AS tt1_hospital_transit_s,
    COALESCE(p.ho_au1, p.ho_tc1)::SMALLINT AS tt1_hospital_auto_s,
    COALESCE(p.ho_au2, p.ho_au1, p.ho_tc1)::SMALLINT AS tt2_hospital_auto_s,
    p.mw_au1::SMALLINT AS tt1_motorway_onramp_auto_s,
    p.pr_au1::SMALLINT AS tt1_primary_road_auto_s,
    p.se_au1::SMALLINT AS tt1_secondary_road_auto_s,
    m.dist_motorway_track_m::DOUBLE AS dist_motorway_track_m,
    m.dist_primary_track_m::DOUBLE AS dist_primary_track_m,
    m.dist_rail_track_m::DOUBLE AS dist_rail_track_m,
    m.dist_tram_track_m::DOUBLE AS dist_tram_track_m,
    ROUND(m.dist_motorway_track_m / GREATEST(30.0, COALESCE(p.mw_au1, 300.0)), 2)::DOUBLE AS quiet_motorway_access_ratio,
    ROUND(m.dist_primary_track_m / GREATEST(15.0, COALESCE(p.pr_au1, 120.0)), 2)::DOUBLE AS quiet_primary_access_ratio,
    ROUND(m.dist_tram_track_m / GREATEST(15.0, COALESCE(p.tr_tt1, 300.0)), 2)::DOUBLE AS quiet_tram_access_ratio,
    ROUND(GREATEST(1.0, COALESCE(p.d1_park_walk_m, m.dist_park_perim_m) / GREATEST({barrier_floor_m}, m.dist_park_perim_m)), 2)::DOUBLE AS barrier_ratio_park_walk,
    ROUND(GREATEST(1.0, COALESCE(p.d1_campus_walk_m, m.dist_campus_perim_m) / GREATEST({barrier_floor_m}, m.dist_campus_perim_m)), 2)::DOUBLE AS barrier_ratio_campus_walk,
    COALESCE(gc.gravity_food_walk, 0.0)::DOUBLE AS gravity_food_walk,
    COALESCE(gc.circuity_walk, {default_circ_walk})::DOUBLE AS circuity_walk,
    ROUND(COALESCE(pr.tc_vs_car_ratio, 1.0), 2)::DOUBLE AS tc_vs_car_ratio
FROM active_magnets m
LEFT JOIN tmp_tt_pivot_aux p ON m.h3_res12 = p.h3_res12
LEFT JOIN tmp_tt_gravity_circuity gc ON m.h3_res12 = gc.origin_res12
LEFT JOIN probes_dedup pr ON m.h3_res9 = pr.parent_res9
ORDER BY m.h3_res12 ASC;
