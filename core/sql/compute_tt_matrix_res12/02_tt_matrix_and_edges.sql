-- core/sql/compute_tt_matrix_res12/02_tt_matrix_and_edges.sql
-- VERSION ID: 02
-- [REG-VAL-05] & [GLOBAL-ARC-50] Builds res12_tt_edges, multi-segment local transit times, and ranked tt1/tt2/delta_tt3_tt1.

CREATE OR REPLACE TABLE {output_edges_table_name} AS
WITH anchor11_coords AS (SELECT h3_res12 AS anchor_res11, x_3812 AS a11_x, y_3812 AS a11_y FROM tmp_tt_road_magnets),
mag_a11_offsets AS (
    SELECT m.h3_res12, m.anchor_res11_h3_res12,
        SQRT((m.x_3812 - COALESCE(a.a11_x, m.x_3812))*(m.x_3812 - COALESCE(a.a11_x, m.x_3812)) + (m.y_3812 - COALESCE(a.a11_y, m.y_3812))*(m.y_3812 - COALESCE(a.a11_y, m.y_3812))) AS d11_m
    FROM tmp_tt_road_magnets m LEFT JOIN anchor11_coords a ON m.anchor_res11_h3_res12 = a.anchor_res11
)
SELECT mo.h3_res12::BIGINT AS origin_res12, g.target_res12::BIGINT AS target_res12, g.mode::VARCHAR AS mode,
    GREATEST(0, g.travel_time_sec + CAST(ROUND(mo.d11_m / CASE g.mode WHEN 'pedestrian' THEN 1.33 WHEN 'bicycle' THEN 4.50 ELSE 9.70 END) AS SMALLINT))::SMALLINT AS travel_time_sec,
    GREATEST(0, g.network_dist_m + CAST(ROUND(mo.d11_m) AS INTEGER))::INTEGER AS network_dist_m
FROM mag_a11_offsets mo JOIN v_tt_local_graph g ON mo.anchor_res11_h3_res12 = g.origin_res12
ORDER BY origin_res12 ASC, target_res12 ASC, mode ASC;

CREATE OR REPLACE TEMP TABLE tmp_tt_local_ranked AS
WITH entity_best AS (
    SELECT g.origin_res12, g.mode,
        CASE
            WHEN f.tuple_slug = 'lu_park__park' THEN 'park'
            WHEN f.tuple_slug = 'poi_food_and_beverage_store__grocery_store' THEN 'grocery'
            WHEN f.tuple_slug = 'poi_pharmacy_and_drug_store__pharmacy' THEN 'pharmacy'
            WHEN f.tuple_slug LIKE 'stop_%__stop_tram' THEN 'tram_stop'
            WHEN f.tuple_slug LIKE 'stop_%__stop_bus' THEN 'bus_stop'
            WHEN f.tuple_slug LIKE 'stop_%__stop_rail' THEN 'sncb_rail'
            ELSE f.tuple_slug
        END AS cat_key,
        f.entity_id,
        MIN(g.travel_time_sec)::SMALLINT AS travel_time_sec,
        MIN(g.network_dist_m)::INTEGER AS network_dist_m
    FROM {output_edges_table_name} g JOIN tmp_tt_local_features f ON g.target_res12 = f.target_res12
    GROUP BY 1, 2, 3, 4
),
stop_walk AS (
    SELECT origin_res12,
        MIN(travel_time_sec) FILTER (WHERE cat_key = 'tram_stop') AS min_tram_walk_s,
        MIN(travel_time_sec) FILTER (WHERE cat_key = 'bus_stop') AS min_bus_walk_s
    FROM entity_best WHERE mode = 'pedestrian' GROUP BY 1
),
ranked AS (
    SELECT eb.*,
        LEAST(
            eb.travel_time_sec,
            COALESCE(
                LEAST(
                    sw.min_tram_walk_s + {transit_wait_penalty_sec} + CAST(ROUND(eb.network_dist_m / {transit_tram_rail_speed_mps}) AS INTEGER),
                    sw.min_bus_walk_s + {transit_wait_penalty_sec} + CAST(ROUND(eb.network_dist_m / {transit_bus_speed_mps}) AS INTEGER)
                ),
                eb.travel_time_sec
            )
        )::SMALLINT AS transit_time_sec,
        row_number() OVER (PARTITION BY eb.origin_res12, eb.mode, eb.cat_key ORDER BY eb.travel_time_sec ASC, eb.network_dist_m ASC, eb.entity_id ASC)::INTEGER AS rk
    FROM entity_best eb LEFT JOIN stop_walk sw ON eb.origin_res12 = sw.origin_res12
)
SELECT origin_res12, mode, cat_key,
    MAX(travel_time_sec) FILTER (WHERE rk = 1)::SMALLINT AS tt1_sec,
    MAX(travel_time_sec) FILTER (WHERE rk = 2)::SMALLINT AS tt2_sec,
    (MAX(travel_time_sec) FILTER (WHERE rk = 3) - MAX(travel_time_sec) FILTER (WHERE rk = 1))::SMALLINT AS delta_tt3_tt1_sec,
    MIN(transit_time_sec)::SMALLINT AS tt1_transit_sec
FROM ranked WHERE rk <= 3 GROUP BY 1, 2, 3;

CREATE OR REPLACE TEMP TABLE tmp_tt_gravity_circuity AS
WITH walk_pairs AS (
    SELECT g.origin_res12, g.network_dist_m,
        SQRT((m.x_3812 - t.x_3812)*(m.x_3812 - t.x_3812) + (m.y_3812 - t.y_3812)*(m.y_3812 - t.y_3812)) AS euclid_m
    FROM {output_edges_table_name} g JOIN tmp_tt_road_magnets m ON g.origin_res12 = m.h3_res12
    JOIN tmp_tt_unique_local_targets t ON g.target_res12 = t.target_res12 WHERE g.mode = 'pedestrian' AND g.network_dist_m > 15
),
circ AS (
    SELECT origin_res12, ROUND(MEDIAN(LEAST(4.0, GREATEST(1.0, network_dist_m / NULLIF(euclid_m, 0.0)))), 3)::DOUBLE AS circuity_walk
    FROM walk_pairs WHERE euclid_m >= 25.0 AND euclid_m <= 600.0 GROUP BY 1
),
food_dedup AS (
    SELECT g.origin_res12, f.entity_id, MIN(g.travel_time_sec) AS tt_sec
    FROM {output_edges_table_name} g JOIN tmp_tt_local_features f ON g.target_res12 = f.target_res12
    WHERE g.mode = 'pedestrian' AND f.tuple_slug IN ('poi_food_and_beverage_store__grocery_store', 'poi_convenience_store__convenience_store', 'poi_casual_eatery__bakery', 'poi_restaurant__restaurant') GROUP BY 1, 2
),
grav AS (SELECT origin_res12, ROUND(SUM(EXP(-{hansen_beta} * tt_sec)), 3)::DOUBLE AS gravity_food_walk FROM food_dedup GROUP BY 1)
SELECT m.h3_res12 AS origin_res12, COALESCE(c.circuity_walk, 1.25)::DOUBLE AS circuity_walk, COALESCE(gv.gravity_food_walk, 0.0)::DOUBLE AS gravity_food_walk
FROM (SELECT DISTINCT origin_res12 AS h3_res12 FROM {output_edges_table_name}) m
LEFT JOIN circ c ON m.h3_res12 = c.origin_res12 LEFT JOIN grav gv ON m.h3_res12 = gv.origin_res12;
