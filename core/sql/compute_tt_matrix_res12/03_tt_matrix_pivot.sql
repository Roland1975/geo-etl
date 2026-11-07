-- core/sql/compute_tt_matrix_res12/03_tt_matrix_pivot.sql
-- VERSION ID: 02
-- [REG-VAL-05] & [GLOBAL-ARC-50] Pivots local and macro travel times (walk, bike, transit, auto) and quiet access ratios into res12_tt_matrix.
CREATE OR REPLACE TEMP TABLE tmp_tt_macro_parent AS
WITH macro_entity_best AS (
    SELECT g.parent_res9, g.mode,
        CASE
            WHEN f.tuple_slug LIKE 'stop_%__stop_rail' THEN 'sncb_rail' WHEN f.tuple_slug IN ('poi_government_office__town_hall', 'poi_government_office__government_office') THEN 'town_hall' WHEN f.tuple_slug IN ('poi_hospital__hospital', 'lu_medical__hospital') THEN 'hospital' WHEN f.tuple_slug IN ('highway_motorway_onramp', 'highway_motorway_axis') THEN 'motorway_onramp' WHEN f.tuple_slug = 'highway_primary_road' THEN 'primary_road' ELSE 'secondary_road'
        END AS macro_cat,
        f.entity_id,
        MIN(g.travel_time_sec)::SMALLINT AS travel_time_sec,
        MIN(g.network_dist_m)::INTEGER AS network_dist_m
    FROM v_tt_macro_graph g JOIN tmp_tt_macro_features f ON g.target_res12 = f.target_res12
    GROUP BY 1, 2, 3, 4
),
macro_ranked AS (
    SELECT *,
        row_number() OVER (PARTITION BY parent_res9, mode, macro_cat ORDER BY travel_time_sec ASC, network_dist_m ASC, entity_id ASC)::INTEGER AS rk
    FROM macro_entity_best
)
SELECT parent_res9, mode, macro_cat,
    MAX(travel_time_sec) FILTER (WHERE rk = 1)::SMALLINT AS tt1_parent_sec,
    MAX(travel_time_sec) FILTER (WHERE rk = 2)::SMALLINT AS tt2_parent_sec,
    MAX(network_dist_m) FILTER (WHERE rk = 1)::INTEGER AS dist1_parent_m
FROM macro_ranked WHERE rk <= 2 GROUP BY 1, 2, 3;
CREATE OR REPLACE TABLE {output_table_name} AS
WITH mag_offsets AS (
    SELECT m.h3_res12, m.h3_res9, m.street_fr, m.road_class,
        m.dist_motorway_track_m, m.dist_primary_track_m, m.dist_rail_track_m, m.dist_tram_track_m,
        ROUND(SQRT((m.x_3812 - p.ax_3812)*(m.x_3812 - p.ax_3812) + (m.y_3812 - p.ay_3812)*(m.y_3812 - p.ay_3812)), 1)::DOUBLE AS dist_to_parent_anchor_m
    FROM tmp_tt_road_magnets m JOIN tmp_tt_sampled_parents p ON m.h3_res9 = p.parent_res9
    WHERE m.h3_res12 IN (SELECT DISTINCT origin_res12 FROM {output_edges_table_name})
),
loc_piv AS (
    SELECT origin_res12 AS h3_res12,
        MAX(tt1_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'park') AS tt1_park_walk_s, MAX(tt2_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'park') AS tt2_park_walk_s, MAX(delta_tt3_tt1_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'park') AS delta_tt3_tt1_park_walk_s, MAX(tt1_transit_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'park') AS tt1_park_transit_s,
        MAX(tt1_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'grocery') AS tt1_grocery_walk_s, MAX(tt2_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'grocery') AS tt2_grocery_walk_s, MAX(delta_tt3_tt1_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'grocery') AS delta_tt3_tt1_grocery_walk_s, MAX(tt1_transit_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'grocery') AS tt1_grocery_transit_s,
        MAX(tt1_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'pharmacy') AS tt1_pharmacy_walk_s, MAX(tt2_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'pharmacy') AS tt2_pharmacy_walk_s, MAX(delta_tt3_tt1_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'pharmacy') AS delta_tt3_tt1_pharmacy_walk_s,
        MAX(tt1_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'tram_stop') AS tt1_tram_stop_walk_s, MAX(tt2_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'tram_stop') AS tt2_tram_stop_walk_s, MAX(delta_tt3_tt1_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'tram_stop') AS delta_tt3_tt1_tram_stop_walk_s,
        MAX(tt1_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'bus_stop') AS tt1_bus_stop_walk_s, MAX(tt2_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'bus_stop') AS tt2_bus_stop_walk_s, MAX(delta_tt3_tt1_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'bus_stop') AS delta_tt3_tt1_bus_stop_walk_s,
        MAX(tt1_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'sncb_rail') AS loc_sncb_walk_s,
        MAX(tt1_transit_sec) FILTER (WHERE mode = 'pedestrian' AND cat_key = 'sncb_rail') AS loc_sncb_transit_s
    FROM tmp_tt_local_ranked GROUP BY 1
),
mac_piv AS (
    SELECT parent_res9 AS h3_res9,
        MAX(tt1_parent_sec) FILTER (WHERE mode = 'pedestrian' AND macro_cat = 'sncb_rail') AS p_sncb_walk_s, MAX(tt1_parent_sec) FILTER (WHERE mode = 'bicycle' AND macro_cat = 'sncb_rail') AS p_sncb_bike_s, MAX(tt1_parent_sec) FILTER (WHERE mode = 'auto' AND macro_cat = 'sncb_rail') AS p_sncb_auto_s, MAX(tt2_parent_sec) FILTER (WHERE mode = 'auto' AND macro_cat = 'sncb_rail') AS p2_sncb_auto_s, MAX(dist1_parent_m) FILTER (WHERE mode = 'auto' AND macro_cat = 'sncb_rail') AS d_sncb_m,
        MAX(tt1_parent_sec) FILTER (WHERE mode = 'pedestrian' AND macro_cat = 'town_hall') AS p_th_walk_s, MAX(tt1_parent_sec) FILTER (WHERE mode = 'auto' AND macro_cat = 'town_hall') AS p_th_auto_s, MAX(dist1_parent_m) FILTER (WHERE mode = 'auto' AND macro_cat = 'town_hall') AS d_th_m,
        MAX(tt1_parent_sec) FILTER (WHERE mode = 'pedestrian' AND macro_cat = 'hospital') AS p_hosp_walk_s, MAX(tt1_parent_sec) FILTER (WHERE mode = 'auto' AND macro_cat = 'hospital') AS p_hosp_auto_s, MAX(tt2_parent_sec) FILTER (WHERE mode = 'auto' AND macro_cat = 'hospital') AS p2_hosp_auto_s, MAX(dist1_parent_m) FILTER (WHERE mode = 'auto' AND macro_cat = 'hospital') AS d_hosp_m,
        MIN(tt1_parent_sec) FILTER (WHERE mode = 'auto' AND macro_cat = 'motorway_onramp') AS p_mw_auto_s, MAX(tt1_parent_sec) FILTER (WHERE mode = 'auto' AND macro_cat = 'primary_road') AS p_pr_auto_s, MAX(tt1_parent_sec) FILTER (WHERE mode = 'auto' AND macro_cat = 'secondary_road') AS p_sec_auto_s
    FROM tmp_tt_macro_parent GROUP BY 1
)
SELECT mo.h3_res12::BIGINT AS h3_res12, mo.h3_res9::BIGINT AS h3_res9, mo.street_fr::VARCHAR AS street_fr, mo.road_class::VARCHAR AS road_class, mo.dist_to_parent_anchor_m::DOUBLE AS dist_to_parent_anchor_m,
    lp.tt1_park_walk_s::SMALLINT AS tt1_park_walk_s, lp.tt2_park_walk_s::SMALLINT AS tt2_park_walk_s, lp.delta_tt3_tt1_park_walk_s::SMALLINT AS delta_tt3_tt1_park_walk_s, lp.tt1_park_transit_s::SMALLINT AS tt1_park_transit_s,
    lp.tt1_grocery_walk_s::SMALLINT AS tt1_grocery_walk_s, lp.tt2_grocery_walk_s::SMALLINT AS tt2_grocery_walk_s, lp.delta_tt3_tt1_grocery_walk_s::SMALLINT AS delta_tt3_tt1_grocery_walk_s, lp.tt1_grocery_transit_s::SMALLINT AS tt1_grocery_transit_s,
    lp.tt1_pharmacy_walk_s::SMALLINT AS tt1_pharmacy_walk_s, lp.tt2_pharmacy_walk_s::SMALLINT AS tt2_pharmacy_walk_s, lp.delta_tt3_tt1_pharmacy_walk_s::SMALLINT AS delta_tt3_tt1_pharmacy_walk_s,
    lp.tt1_tram_stop_walk_s::SMALLINT AS tt1_tram_stop_walk_s, lp.tt2_tram_stop_walk_s::SMALLINT AS tt2_tram_stop_walk_s, lp.delta_tt3_tt1_tram_stop_walk_s::SMALLINT AS delta_tt3_tt1_tram_stop_walk_s,
    lp.tt1_bus_stop_walk_s::SMALLINT AS tt1_bus_stop_walk_s, lp.tt2_bus_stop_walk_s::SMALLINT AS tt2_bus_stop_walk_s, lp.delta_tt3_tt1_bus_stop_walk_s::SMALLINT AS delta_tt3_tt1_bus_stop_walk_s,
    COALESCE(lp.loc_sncb_walk_s, (mp.p_sncb_walk_s + CAST(ROUND(mo.dist_to_parent_anchor_m / {offset_walk_mps}) AS SMALLINT)))::SMALLINT AS tt1_sncb_rail_walk_s,
    (mp.p_sncb_bike_s + CAST(ROUND(mo.dist_to_parent_anchor_m / {offset_bike_mps}) AS SMALLINT))::SMALLINT AS tt1_sncb_rail_bike_s,
    LEAST(COALESCE(lp.loc_sncb_walk_s, (mp.p_sncb_walk_s + CAST(ROUND(mo.dist_to_parent_anchor_m / {offset_walk_mps}) AS SMALLINT))), COALESCE(lp.loc_sncb_transit_s, (COALESCE(lp.tt1_tram_stop_walk_s, lp.tt1_bus_stop_walk_s, CAST(ROUND(mo.dist_to_parent_anchor_m / {offset_walk_mps}) AS SMALLINT)) + {transit_wait_penalty_sec} + CAST(ROUND(COALESCE(mp.d_sncb_m / {transit_tram_rail_speed_mps}, mp.p_sncb_auto_s * COALESCE(tc.tc_vs_car_ratio, 1.2))) AS SMALLINT))))::SMALLINT AS tt1_sncb_rail_transit_s,
    (mp.p_sncb_auto_s + CAST(ROUND(mo.dist_to_parent_anchor_m / {offset_auto_mps}) AS SMALLINT))::SMALLINT AS tt1_sncb_rail_auto_s,
    (mp.p2_sncb_auto_s + CAST(ROUND(mo.dist_to_parent_anchor_m / {offset_auto_mps}) AS SMALLINT))::SMALLINT AS tt2_sncb_rail_auto_s,
    LEAST((mp.p_th_walk_s + CAST(ROUND(mo.dist_to_parent_anchor_m / {offset_walk_mps}) AS SMALLINT)), (COALESCE(lp.tt1_tram_stop_walk_s, lp.tt1_bus_stop_walk_s, CAST(ROUND(mo.dist_to_parent_anchor_m / {offset_walk_mps}) AS SMALLINT)) + {transit_wait_penalty_sec} + CAST(ROUND(COALESCE(mp.d_th_m / {transit_tram_rail_speed_mps}, mp.p_th_auto_s * COALESCE(tc.tc_vs_car_ratio, 1.2))) AS SMALLINT)))::SMALLINT AS tt1_town_hall_transit_s,
    (mp.p_th_auto_s + CAST(ROUND(mo.dist_to_parent_anchor_m / {offset_auto_mps}) AS SMALLINT))::SMALLINT AS tt1_town_hall_auto_s,
    LEAST((mp.p_hosp_walk_s + CAST(ROUND(mo.dist_to_parent_anchor_m / {offset_walk_mps}) AS SMALLINT)), (COALESCE(lp.tt1_tram_stop_walk_s, lp.tt1_bus_stop_walk_s, CAST(ROUND(mo.dist_to_parent_anchor_m / {offset_walk_mps}) AS SMALLINT)) + {transit_wait_penalty_sec} + CAST(ROUND(COALESCE(mp.d_hosp_m / {transit_tram_rail_speed_mps}, mp.p_hosp_auto_s * COALESCE(tc.tc_vs_car_ratio, 1.2))) AS SMALLINT)))::SMALLINT AS tt1_hospital_transit_s,
    (mp.p_hosp_auto_s + CAST(ROUND(mo.dist_to_parent_anchor_m / {offset_auto_mps}) AS SMALLINT))::SMALLINT AS tt1_hospital_auto_s,
    (mp.p2_hosp_auto_s + CAST(ROUND(mo.dist_to_parent_anchor_m / {offset_auto_mps}) AS SMALLINT))::SMALLINT AS tt2_hospital_auto_s,
    (mp.p_mw_auto_s + CAST(ROUND(mo.dist_to_parent_anchor_m / {offset_auto_mps}) AS SMALLINT))::SMALLINT AS tt1_motorway_onramp_auto_s,
    (mp.p_pr_auto_s + CAST(ROUND(mo.dist_to_parent_anchor_m / {offset_auto_mps}) AS SMALLINT))::SMALLINT AS tt1_primary_road_auto_s,
    (mp.p_sec_auto_s + CAST(ROUND(mo.dist_to_parent_anchor_m / {offset_auto_mps}) AS SMALLINT))::SMALLINT AS tt1_secondary_road_auto_s,
    mo.dist_motorway_track_m::DOUBLE AS dist_motorway_track_m, mo.dist_primary_track_m::DOUBLE AS dist_primary_track_m,
    mo.dist_rail_track_m::DOUBLE AS dist_rail_track_m, mo.dist_tram_track_m::DOUBLE AS dist_tram_track_m,
    ROUND(mo.dist_motorway_track_m / GREATEST(30.0, COALESCE(mp.p_mw_auto_s + mo.dist_to_parent_anchor_m / {offset_auto_mps}, 300.0)), 2)::DOUBLE AS quiet_motorway_access_ratio,
    ROUND(mo.dist_primary_track_m / GREATEST(15.0, COALESCE(mp.p_pr_auto_s + mo.dist_to_parent_anchor_m / {offset_auto_mps}, 120.0)), 2)::DOUBLE AS quiet_primary_access_ratio,
    ROUND(mo.dist_tram_track_m / GREATEST(15.0, COALESCE(lp.tt1_tram_stop_walk_s, 300.0)), 2)::DOUBLE AS quiet_tram_access_ratio,
    COALESCE(gc.gravity_food_walk, 0.0)::DOUBLE AS gravity_food_walk, COALESCE(gc.circuity_walk, {default_circ_walk})::DOUBLE AS circuity_walk, COALESCE(tc.tc_vs_car_ratio, 1.0)::DOUBLE AS tc_vs_car_ratio
FROM mag_offsets mo LEFT JOIN loc_piv lp ON mo.h3_res12 = lp.h3_res12 LEFT JOIN mac_piv mp ON mo.h3_res9 = mp.h3_res9 LEFT JOIN tmp_tt_gravity_circuity gc ON mo.h3_res12 = gc.origin_res12 LEFT JOIN v_tt_tc_routes tc ON mo.h3_res9 = tc.parent_res9 ORDER BY mo.h3_res12 ASC;
