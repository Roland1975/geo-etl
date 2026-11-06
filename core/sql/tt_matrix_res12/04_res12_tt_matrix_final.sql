-- core/sql/tt_matrix_res12/04_res12_tt_matrix_final.sql
-- VERSION ID: 01
-- [REG-VAL-05] & [GLOBAL-ARC-50] Materializes res12_tt_matrix ordered by h3_res12 ASC.

CREATE OR REPLACE TEMP TABLE tmp_tt_macro_parent AS
SELECT g.parent_res9, g.mode, f.tuple_slug, MIN(g.travel_time_sec)::SMALLINT AS tt1_parent_sec
FROM v_tt_macro_graph g JOIN tmp_tt_macro_features f ON g.target_res12 = f.target_res12 GROUP BY 1, 2, 3;

CREATE OR REPLACE TABLE {output_table_name} AS
WITH mag_offsets AS (
    SELECT m.h3_res12, m.h3_res9, m.street_fr, m.road_class, m.dist_motorway_track_m, m.dist_primary_track_m,
        ROUND(SQRT((m.x_3812 - p.ax_3812)*(m.x_3812 - p.ax_3812) + (m.y_3812 - p.ay_3812)*(m.y_3812 - p.ay_3812)), 1)::DOUBLE AS dist_to_parent_anchor_m
    FROM tmp_tt_road_magnets m JOIN tmp_tt_sampled_parents p ON m.h3_res9 = p.parent_res9 WHERE m.h3_res12 IN (SELECT DISTINCT origin_res12 FROM v_tt_local_graph)
),
loc_piv AS (
    SELECT origin_res12 AS h3_res12,
        MAX(tt1_sec) FILTER (WHERE mode = 'pedestrian' AND tuple_slug = 'lu_park__park') AS tt1_park_walk_s,
        MAX(delta_tt3_tt1_sec) FILTER (WHERE mode = 'pedestrian' AND tuple_slug = 'lu_park__park') AS delta_tt3_tt1_park_walk_s,
        MAX(tt1_sec) FILTER (WHERE mode = 'pedestrian' AND tuple_slug = 'poi_food_and_beverage_store__grocery_store') AS tt1_grocery_walk_s,
        MAX(delta_tt3_tt1_sec) FILTER (WHERE mode = 'pedestrian' AND tuple_slug = 'poi_food_and_beverage_store__grocery_store') AS delta_tt3_tt1_grocery_walk_s,
        MAX(tt1_sec) FILTER (WHERE mode = 'pedestrian' AND tuple_slug = 'poi_pharmacy_and_drug_store__pharmacy') AS tt1_pharmacy_walk_s,
        MAX(tt1_sec) FILTER (WHERE mode = 'pedestrian' AND tuple_slug IN ('stop_stib__stop_tram', 'stop_stib__stop_bus')) AS tt1_stib_stop_walk_s
    FROM tmp_tt_local_ranked GROUP BY 1
),
mac_piv AS (
    SELECT parent_res9 AS h3_res9,
        MAX(tt1_parent_sec) FILTER (WHERE mode = 'auto' AND tuple_slug = 'stop_sncb__stop_rail') AS p_sncb_auto_s,
        MAX(tt1_parent_sec) FILTER (WHERE mode = 'bicycle' AND tuple_slug = 'stop_sncb__stop_rail') AS p_sncb_bike_s,
        MAX(tt1_parent_sec) FILTER (WHERE mode = 'auto' AND tuple_slug IN ('poi_government_office__town_hall', 'poi_government_office__government_office')) AS p_townhall_auto_s,
        MAX(tt1_parent_sec) FILTER (WHERE mode = 'auto' AND tuple_slug IN ('poi_hospital__hospital', 'lu_medical__hospital')) AS p_hospital_auto_s,
        MIN(tt1_parent_sec) FILTER (WHERE mode = 'auto' AND tuple_slug IN ('highway_motorway_onramp', 'highway_motorway_axis')) AS p_motorway_onramp_auto_s,
        MAX(tt1_parent_sec) FILTER (WHERE mode = 'auto' AND tuple_slug = 'highway_primary_road') AS p_primary_road_auto_s,
        MAX(tt1_parent_sec) FILTER (WHERE mode = 'auto' AND tuple_slug = 'highway_secondary_road') AS p_secondary_road_auto_s
    FROM tmp_tt_macro_parent GROUP BY 1
)
SELECT mo.h3_res12::BIGINT AS h3_res12, mo.h3_res9::BIGINT AS h3_res9, mo.street_fr::VARCHAR AS street_fr, mo.road_class::VARCHAR AS road_class, mo.dist_to_parent_anchor_m::DOUBLE AS dist_to_parent_anchor_m,
    lp.tt1_park_walk_s::SMALLINT AS tt1_park_walk_s, lp.delta_tt3_tt1_park_walk_s::SMALLINT AS delta_tt3_tt1_park_walk_s, lp.tt1_grocery_walk_s::SMALLINT AS tt1_grocery_walk_s, lp.delta_tt3_tt1_grocery_walk_s::SMALLINT AS delta_tt3_tt1_grocery_walk_s, lp.tt1_pharmacy_walk_s::SMALLINT AS tt1_pharmacy_walk_s, lp.tt1_stib_stop_walk_s::SMALLINT AS tt1_stib_stop_walk_s,
    (mp.p_sncb_auto_s + CAST(ROUND(mo.dist_to_parent_anchor_m / 9.7) AS SMALLINT))::SMALLINT AS tt1_sncb_rail_auto_s, (mp.p_sncb_bike_s + CAST(ROUND(mo.dist_to_parent_anchor_m / 4.5) AS SMALLINT))::SMALLINT AS tt1_sncb_rail_bike_s, (mp.p_townhall_auto_s + CAST(ROUND(mo.dist_to_parent_anchor_m / 9.7) AS SMALLINT))::SMALLINT AS tt1_town_hall_auto_s, (mp.p_hospital_auto_s + CAST(ROUND(mo.dist_to_parent_anchor_m / 9.7) AS SMALLINT))::SMALLINT AS tt1_hospital_auto_s, (mp.p_motorway_onramp_auto_s + CAST(ROUND(mo.dist_to_parent_anchor_m / 9.7) AS SMALLINT))::SMALLINT AS tt1_motorway_onramp_auto_s, (mp.p_primary_road_auto_s + CAST(ROUND(mo.dist_to_parent_anchor_m / 9.7) AS SMALLINT))::SMALLINT AS tt1_primary_road_auto_s, (mp.p_secondary_road_auto_s + CAST(ROUND(mo.dist_to_parent_anchor_m / 9.7) AS SMALLINT))::SMALLINT AS tt1_secondary_road_auto_s,
    mo.dist_motorway_track_m::DOUBLE AS dist_motorway_track_m, mo.dist_primary_track_m::DOUBLE AS dist_primary_track_m,
    ROUND(mo.dist_motorway_track_m / GREATEST(30.0, COALESCE(mp.p_motorway_onramp_auto_s + mo.dist_to_parent_anchor_m / 9.7, 300.0)), 2)::DOUBLE AS quiet_motorway_access_ratio, ROUND(mo.dist_primary_track_m / GREATEST(15.0, COALESCE(mp.p_primary_road_auto_s + mo.dist_to_parent_anchor_m / 9.7, 120.0)), 2)::DOUBLE AS quiet_primary_access_ratio,
    COALESCE(gc.gravity_food_walk, 0.0)::DOUBLE AS gravity_food_walk, COALESCE(gc.circuity_walk, 1.25)::DOUBLE AS circuity_walk, COALESCE(tc.tc_vs_car_ratio, 1.0)::DOUBLE AS tc_vs_car_ratio
FROM mag_offsets mo LEFT JOIN loc_piv lp ON mo.h3_res12 = lp.h3_res12 LEFT JOIN mac_piv mp ON mo.h3_res9 = mp.h3_res9 LEFT JOIN tmp_tt_gravity_circuity gc ON mo.h3_res12 = gc.origin_res12 LEFT JOIN v_tt_tc_routes tc ON mo.h3_res9 = tc.parent_res9 ORDER BY mo.h3_res12 ASC;
