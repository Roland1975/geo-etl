-- core/sql/compute_tt_matrix_res12/02_tt_matrix_and_edges.sql
-- VERSION ID: 06
-- [REG-VAL-05], [GLOBAL-ARC-44], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Zero-RAM TEMP VIEW for res12_tt_edges (<= max_edge_tt_sec) and rep_res12 pre-aggregated pedestrian ranking.

CREATE OR REPLACE TEMP VIEW {output_edges_table_name} AS
SELECT rm.h3_res12::BIGINT AS origin_res12, g.target_res12::BIGINT AS target_res12, g.mode::VARCHAR AS mode,
    GREATEST(0, g.travel_time_sec + CAST(ROUND(rm.d_rep_m / CASE g.mode WHEN 'pedestrian' THEN {offset_walk_mps} WHEN 'bicycle' THEN {offset_bike_mps} ELSE {offset_auto_mps} END) AS SMALLINT))::SMALLINT AS travel_time_sec,
    GREATEST(0, g.network_dist_m + CAST(ROUND(rm.d_rep_m) AS INTEGER))::INTEGER AS network_dist_m
FROM tmp_tt_rep_mapping rm JOIN v_tt_local_graph g ON rm.rep_res12 = g.origin_res12
WHERE g.travel_time_sec + CAST(ROUND(rm.d_rep_m / CASE g.mode WHEN 'pedestrian' THEN {offset_walk_mps} WHEN 'bicycle' THEN {offset_bike_mps} ELSE {offset_auto_mps} END) AS SMALLINT) <= {max_edge_tt_sec};

CREATE OR REPLACE TEMP TABLE tmp_tt_local_ranked AS
WITH rep_entity_best AS (
    SELECT g.origin_res12 AS rep_res12, f.cat_key, f.entity_idx,
        MIN(g.travel_time_sec)::SMALLINT AS travel_time_sec, MIN(g.network_dist_m)::INTEGER AS network_dist_m
    FROM v_tt_local_graph g JOIN tmp_tt_local_features f ON g.target_res12 = f.target_res12
    WHERE g.mode = 'pedestrian' AND f.cat_key IS NOT NULL GROUP BY 1, 2, 3
),
rep_stop_walk AS (
    SELECT rep_res12, MIN(travel_time_sec) FILTER (WHERE cat_key = 'tram_stop') AS min_tram_walk_s,
        MIN(travel_time_sec) FILTER (WHERE cat_key = 'bus_stop') AS min_bus_walk_s
    FROM rep_entity_best GROUP BY 1
),
rep_ranked AS (
    SELECT eb.rep_res12, eb.cat_key, eb.travel_time_sec, eb.network_dist_m, sw.min_tram_walk_s, sw.min_bus_walk_s,
        row_number() OVER (PARTITION BY eb.rep_res12, eb.cat_key ORDER BY eb.travel_time_sec ASC, eb.network_dist_m ASC, eb.entity_idx ASC)::INTEGER AS rk
    FROM rep_entity_best eb LEFT JOIN rep_stop_walk sw ON eb.rep_res12 = sw.rep_res12 QUALIFY rk <= 3
)
SELECT rm.h3_res12 AS origin_res12, 'pedestrian'::VARCHAR AS mode, rr.cat_key,
    MAX(rr.travel_time_sec + CAST(ROUND(rm.d_rep_m / {offset_walk_mps}) AS SMALLINT)) FILTER (WHERE rr.rk = 1)::SMALLINT AS tt1_sec,
    MAX(rr.travel_time_sec + CAST(ROUND(rm.d_rep_m / {offset_walk_mps}) AS SMALLINT)) FILTER (WHERE rr.rk = 2)::SMALLINT AS tt2_sec,
    (MAX(rr.travel_time_sec) FILTER (WHERE rr.rk = 3) - MAX(rr.travel_time_sec) FILTER (WHERE rr.rk = 1))::SMALLINT AS delta_tt3_tt1_sec,
    MIN(LEAST(
        rr.travel_time_sec + CAST(ROUND(rm.d_rep_m / {offset_walk_mps}) AS SMALLINT),
        COALESCE(LEAST(
            rr.min_tram_walk_s + CAST(ROUND(rm.d_rep_m / {offset_walk_mps}) AS SMALLINT) + {transit_wait_penalty_sec} + CAST(ROUND((rr.network_dist_m + rm.d_rep_m) / {transit_tram_rail_speed_mps}) AS INTEGER),
            rr.min_bus_walk_s + CAST(ROUND(rm.d_rep_m / {offset_walk_mps}) AS SMALLINT) + {transit_wait_penalty_sec} + CAST(ROUND((rr.network_dist_m + rm.d_rep_m) / {transit_bus_speed_mps}) AS INTEGER)
        ), rr.travel_time_sec + CAST(ROUND(rm.d_rep_m / {offset_walk_mps}) AS SMALLINT))
    ))::SMALLINT AS tt1_transit_sec
FROM tmp_tt_rep_mapping rm JOIN rep_ranked rr ON rm.rep_res12 = rr.rep_res12 GROUP BY 1, 2, 3;

CREATE OR REPLACE TEMP TABLE tmp_tt_gravity_circuity AS
WITH rep_walk_pairs AS (
    SELECT g.origin_res12 AS rep_res12, g.network_dist_m,
        SQRT((m.x_3812 - t.x_3812)*(m.x_3812 - t.x_3812) + (m.y_3812 - t.y_3812)*(m.y_3812 - t.y_3812)) AS euclid_m
    FROM v_tt_local_graph g JOIN tmp_tt_road_magnets m ON g.origin_res12 = m.h3_res12
    JOIN tmp_tt_unique_local_targets t ON g.target_res12 = t.target_res12 WHERE g.mode = 'pedestrian' AND g.network_dist_m > {circ_min_net_m}
),
rep_circ AS (
    SELECT rep_res12, MEDIAN(LEAST({circ_max_cap}, GREATEST(1.0, network_dist_m / NULLIF(euclid_m, 0.0))))::DOUBLE AS circuity_walk
    FROM rep_walk_pairs WHERE euclid_m >= {circ_min_euclid_m} AND euclid_m <= {circ_max_euclid_m} GROUP BY 1
),
rep_food AS (
    SELECT g.origin_res12 AS rep_res12, f.entity_idx, MIN(g.travel_time_sec) AS tt_sec
    FROM v_tt_local_graph g JOIN tmp_tt_local_features f ON g.target_res12 = f.target_res12
    WHERE g.mode = 'pedestrian' AND f.is_food_slug GROUP BY 1, 2
),
rep_grav AS (
    SELECT rep_res12, SUM(EXP(-{hansen_beta} * tt_sec))::DOUBLE AS base_gravity FROM rep_food GROUP BY 1
)
SELECT rm.h3_res12 AS origin_res12, ROUND(COALESCE(c.circuity_walk, {default_circ_walk}), 3)::DOUBLE AS circuity_walk,
    ROUND(COALESCE(gv.base_gravity * EXP(-{hansen_beta} * (rm.d_rep_m / {offset_walk_mps})), 0.0), 3)::DOUBLE AS gravity_food_walk
FROM tmp_tt_rep_mapping rm LEFT JOIN rep_circ c ON rm.rep_res12 = c.rep_res12 LEFT JOIN rep_grav gv ON rm.rep_res12 = gv.rep_res12;
