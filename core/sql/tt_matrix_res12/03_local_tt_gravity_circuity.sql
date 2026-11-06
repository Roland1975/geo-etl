-- core/sql/tt_matrix_res12/03_local_tt_gravity_circuity.sql
-- VERSION ID: 01
-- [REG-VAL-05] Computes local tt1..tt3, delta_tt3_tt1, Hansen food gravity, and walk circuity.

CREATE OR REPLACE TEMP TABLE tmp_tt_local_ranked AS
WITH entity_best AS (
    SELECT g.origin_res12, g.mode, f.tuple_slug, f.entity_id,
        MIN(g.travel_time_sec)::SMALLINT AS travel_time_sec, MIN(g.network_dist_m)::INTEGER AS network_dist_m
    FROM v_tt_local_graph g JOIN tmp_tt_local_features f ON g.target_res12 = f.target_res12
    GROUP BY 1, 2, 3, 4
),
ranked AS (
    SELECT *, row_number() OVER (
        PARTITION BY origin_res12, mode, tuple_slug ORDER BY travel_time_sec ASC, network_dist_m ASC, entity_id ASC
    )::INTEGER AS rk FROM entity_best
)
SELECT origin_res12, mode, tuple_slug,
    MAX(travel_time_sec) FILTER (WHERE rk = 1)::SMALLINT AS tt1_sec,
    (MAX(travel_time_sec) FILTER (WHERE rk = 3) - MAX(travel_time_sec) FILTER (WHERE rk = 1))::SMALLINT AS delta_tt3_tt1_sec
FROM ranked WHERE rk <= 3 GROUP BY 1, 2, 3;

CREATE OR REPLACE TEMP TABLE tmp_tt_gravity_circuity AS
WITH walk_pairs AS (
    SELECT g.origin_res12, g.network_dist_m,
        SQRT((m.x_3812 - t.x_3812)*(m.x_3812 - t.x_3812) + (m.y_3812 - t.y_3812)*(m.y_3812 - t.y_3812)) AS euclid_m
    FROM v_tt_local_graph g JOIN tmp_tt_road_magnets m ON g.origin_res12 = m.h3_res12
    JOIN tmp_tt_unique_local_targets t ON g.target_res12 = t.target_res12
    WHERE g.mode = 'pedestrian' AND g.network_dist_m > 15
),
circ AS (
    SELECT origin_res12, ROUND(MEDIAN(LEAST(4.0, GREATEST(1.0, network_dist_m / NULLIF(euclid_m, 0.0)))), 3)::DOUBLE AS circuity_walk
    FROM walk_pairs WHERE euclid_m >= 25.0 AND euclid_m <= 600.0 GROUP BY 1
),
food_dedup AS (
    SELECT g.origin_res12, f.entity_id, MIN(g.travel_time_sec) AS tt_sec
    FROM v_tt_local_graph g JOIN tmp_tt_local_features f ON g.target_res12 = f.target_res12
    WHERE g.mode = 'pedestrian' AND f.tuple_slug IN (
        'poi_food_and_beverage_store__grocery_store', 'poi_convenience_store__convenience_store',
        'poi_casual_eatery__bakery', 'poi_restaurant__restaurant'
    ) GROUP BY 1, 2
),
grav AS (
    SELECT origin_res12, ROUND(SUM(EXP(-{hansen_beta} * tt_sec)), 3)::DOUBLE AS gravity_food_walk
    FROM food_dedup GROUP BY 1
)
SELECT m.h3_res12 AS origin_res12, COALESCE(c.circuity_walk, 1.25)::DOUBLE AS circuity_walk,
    COALESCE(gv.gravity_food_walk, 0.0)::DOUBLE AS gravity_food_walk
FROM (SELECT DISTINCT origin_res12 AS h3_res12 FROM v_tt_local_graph) m
LEFT JOIN circ c ON m.h3_res12 = c.origin_res12 LEFT JOIN grav gv ON m.h3_res12 = gv.origin_res12;
