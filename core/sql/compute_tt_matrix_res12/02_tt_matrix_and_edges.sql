-- core/sql/compute_tt_matrix_res12/02_tt_matrix_and_edges.sql
-- [REG-VAL-05], [REG-VAL-08], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Zero-HTTP SQL entity deduplication, ranking, Hansen gravity & walk circuity.

CREATE OR REPLACE TEMP TABLE tmp_tt_active_origins AS
SELECT DISTINCT origin_res12::BIGINT AS origin_res12 FROM {tt_edges_expr} WHERE travel_time_sec <= {max_edge_tt_sec}
UNION
SELECT DISTINCT m.h3_res12::BIGINT AS origin_res12 FROM {macro_edges_expr} me JOIN tmp_tt_road_magnets m ON me.parent_res9 = m.h3_res9 JOIN {origin_map_expr} om ON m.h3_res12 = om.h3_res12 JOIN tmp_tt_origins_r11 o ON me.target_res11 = o.origin_res11 WHERE o.anchor_res12 IS NOT NULL AND o.anchor_res12 > 0;
CREATE OR REPLACE TEMP TABLE tmp_tt_all_edges AS
WITH kpi_mode_tgts AS (SELECT DISTINCT TRIM(k.routing_mode)::VARCHAR AS mode, f.target_res12 FROM tmp_cfg_wide_daas_kpis_38 k JOIN tmp_tt_entity_targets f ON TRIM(k.target_group_or_slug) = f.cat_key WHERE LOWER(TRIM(k.enabled)) = 'true' AND TRIM(k.routing_mode) IN ('bicycle', 'transit', 'auto')),
combined_edges AS (
    SELECT e.origin_res12::BIGINT AS origin_res12, e.target_res12::BIGINT AS target_res12, e.mode::VARCHAR AS mode, e.travel_time_sec::SMALLINT AS travel_time_sec, e.network_dist_m::INTEGER AS network_dist_m
    FROM {tt_edges_expr} e LEFT JOIN kpi_mode_tgts kt ON e.mode = kt.mode AND e.target_res12 = kt.target_res12
    WHERE e.travel_time_sec <= {max_edge_tt_sec} AND (e.mode = 'pedestrian' OR kt.target_res12 IS NOT NULL)
    UNION ALL
    SELECT m.h3_res12::BIGINT AS origin_res12, o.anchor_res12::BIGINT AS target_res12, me.mode::VARCHAR AS mode,
        LEAST({max_stored_tt_sec}, GREATEST(0, me.travel_time_sec + CAST(ROUND(m.dist_to_parent_anchor_m / CASE me.mode WHEN 'pedestrian' THEN {offset_walk_mps} WHEN 'bicycle' THEN {offset_bike_mps} ELSE {offset_auto_mps} END) AS INTEGER)))::SMALLINT AS travel_time_sec,
        GREATEST(0, me.network_dist_m + CAST(ROUND(m.dist_to_parent_anchor_m) AS INTEGER))::INTEGER AS network_dist_m
    FROM {macro_edges_expr} me JOIN tmp_tt_road_magnets m ON me.parent_res9 = m.h3_res9 JOIN {origin_map_expr} om ON m.h3_res12 = om.h3_res12 JOIN tmp_tt_origins_r11 o ON me.target_res11 = o.origin_res11 LEFT JOIN kpi_mode_tgts kt ON me.mode = kt.mode AND o.anchor_res12 = kt.target_res12
    WHERE o.anchor_res12 IS NOT NULL AND o.anchor_res12 > 0 AND (me.mode = 'pedestrian' OR kt.target_res12 IS NOT NULL)
)
SELECT origin_res12, target_res12, mode, MIN(travel_time_sec)::SMALLINT AS travel_time_sec, MIN(network_dist_m)::INTEGER AS network_dist_m FROM combined_edges GROUP BY 1, 2, 3;
CREATE OR REPLACE TEMP TABLE tmp_tt_entity_ranked AS
WITH active_mode_cats AS (
    SELECT DISTINCT TRIM(routing_mode)::VARCHAR AS mode, TRIM(target_group_or_slug)::VARCHAR AS cat_key FROM tmp_cfg_wide_daas_kpis_38
    WHERE LOWER(TRIM(enabled)) = 'true' AND TRIM(routing_mode) IN ('pedestrian', 'bicycle', 'transit', 'auto') AND TRIM(target_group_or_slug) NOT IN ('NONE', 'central_hub', 'ALL_LOCAL', 'food_walk', 'campus')
    UNION
    SELECT 'pedestrian'::VARCHAR AS mode, TRIM(target_group_or_slug)::VARCHAR AS cat_key FROM tmp_cfg_wide_daas_kpis_38
    WHERE LOWER(TRIM(enabled)) = 'true' AND TRIM(routing_mode) = 'transit' AND TRIM(target_group_or_slug) NOT IN ('NONE', 'central_hub')
    UNION ALL SELECT 'pedestrian'::VARCHAR, 'edu_higher_university'::VARCHAR
    UNION ALL SELECT 'pedestrian'::VARCHAR, 'hospital'::VARCHAR
),
entity_best_base AS MATERIALIZED (
    SELECT e.origin_res12, e.mode, f.cat_key, f.entity_idx,
        MIN(e.travel_time_sec)::SMALLINT AS travel_time_sec, MIN(e.network_dist_m)::INTEGER AS network_dist_m,
        CASE WHEN e.mode = 'pedestrian' AND f.cat_key IN ('major_park', 'nms_n2_leisure_green_culture', 'edu_higher_university', 'hospital', 'nms_n1_retail_daily', 'nms_n2_quarter_commercial')
             THEN MIN(SQRT((m.x_3812 - f.x_3812)*(m.x_3812 - f.x_3812) + (m.y_3812 - f.y_3812)*(m.y_3812 - f.y_3812)))::DOUBLE ELSE NULL::DOUBLE END AS euclid_dist_m,
        CASE WHEN e.mode = 'pedestrian' AND f.cat_key = 'major_park'
             THEN FIRST(f.label ORDER BY e.travel_time_sec ASC, e.network_dist_m ASC) ELSE NULL::VARCHAR END AS entity_label
    FROM tmp_tt_all_edges e JOIN tmp_tt_entity_targets f ON e.target_res12 = f.target_res12
    JOIN active_mode_cats amc ON e.mode = amc.mode AND f.cat_key = amc.cat_key
    JOIN tmp_tt_road_magnets m ON e.origin_res12 = m.h3_res12
    GROUP BY 1, 2, 3, 4
),
stop_walk AS (
    SELECT origin_res12,
        MIN(travel_time_sec) FILTER (WHERE cat_key IN ('stop_tram_any', 'stop_metro')) AS min_tram_walk_s,
        MIN(travel_time_sec) FILTER (WHERE cat_key = 'stop_bus_any') AS min_bus_walk_s
    FROM entity_best_base WHERE mode = 'pedestrian' GROUP BY 1
),
transit_fallback AS (
    SELECT eb.origin_res12, 'transit'::VARCHAR AS mode, eb.cat_key, eb.entity_idx,
        LEAST(eb.travel_time_sec, COALESCE(LEAST(
            sw.min_tram_walk_s + {transit_wait_penalty_sec} + CAST(ROUND(eb.network_dist_m / {transit_tram_rail_speed_mps}) AS INTEGER),
            sw.min_bus_walk_s + {transit_wait_penalty_sec} + CAST(ROUND(eb.network_dist_m / {transit_bus_speed_mps}) AS INTEGER)
        ), eb.travel_time_sec))::SMALLINT AS travel_time_sec,
        eb.network_dist_m, eb.euclid_dist_m, eb.entity_label
    FROM entity_best_base eb LEFT JOIN stop_walk sw ON eb.origin_res12 = sw.origin_res12
    WHERE eb.mode = 'pedestrian'
      AND eb.cat_key IN (SELECT DISTINCT TRIM(target_group_or_slug) FROM tmp_cfg_wide_daas_kpis_38 WHERE LOWER(TRIM(enabled)) = 'true' AND TRIM(routing_mode) = 'transit' AND TRIM(target_group_or_slug) NOT IN ('NONE', 'central_hub'))
),
entity_best_all AS (
    SELECT origin_res12, mode, cat_key, entity_idx, MIN(travel_time_sec)::SMALLINT AS travel_time_sec, MIN(network_dist_m)::INTEGER AS network_dist_m,
        MIN(euclid_dist_m)::DOUBLE AS euclid_dist_m, FIRST(entity_label ORDER BY travel_time_sec ASC) AS entity_label
    FROM (SELECT * FROM entity_best_base UNION ALL SELECT * FROM transit_fallback) GROUP BY 1, 2, 3, 4
),
max_rk_by_mode_cat AS (
    SELECT TRIM(routing_mode)::VARCHAR AS mode, TRIM(target_group_or_slug)::VARCHAR AS cat_key,
        MAX(GREATEST(1, CAST(TRIM(param_1) AS INTEGER), CAST(TRIM(param_2) AS INTEGER)))::INTEGER AS max_rk
    FROM tmp_cfg_wide_daas_kpis_38
    WHERE LOWER(TRIM(enabled)) = 'true' AND TRIM(calc_rule_enum) IN ('KTH_NEAREST_TT_S', 'DELTA_TT_K_MINUS_1_S', 'DISPERSION_RATIO_TT2_TT1')
    GROUP BY 1, 2
)
SELECT eba.origin_res12, eba.mode, eba.cat_key, eba.entity_idx, eba.travel_time_sec, eba.network_dist_m, eba.euclid_dist_m, eba.entity_label,
    row_number() OVER (PARTITION BY eba.origin_res12, eba.mode, eba.cat_key ORDER BY eba.travel_time_sec ASC, eba.network_dist_m ASC, eba.entity_idx ASC)::INTEGER AS rk
FROM entity_best_all eba LEFT JOIN max_rk_by_mode_cat mr ON eba.mode = mr.mode AND eba.cat_key = mr.cat_key
QUALIFY rk <= COALESCE(mr.max_rk, 1);

CREATE OR REPLACE TEMP TABLE tmp_tt_gravity_circuity AS
WITH walk_pairs AS (
    SELECT e.origin_res12, e.network_dist_m, SQRT((m.x_3812 - t.x_3812)*(m.x_3812 - t.x_3812) + (m.y_3812 - t.y_3812)*(m.y_3812 - t.y_3812)) AS euclid_m
    FROM tmp_tt_all_edges e JOIN tmp_tt_road_magnets m ON e.origin_res12 = m.h3_res12 JOIN tmp_tt_tgt_coords t ON e.target_res12 = t.target_res12
    WHERE e.mode = 'pedestrian' AND e.network_dist_m > {circ_min_net_m}
),
circ AS (
    SELECT origin_res12, MEDIAN(LEAST({circ_max_cap}, GREATEST(1.0, network_dist_m / NULLIF(euclid_m, 0.0))))::DOUBLE AS circuity_walk
    FROM walk_pairs WHERE euclid_m BETWEEN {circ_min_euclid_m} AND {circ_max_euclid_m} GROUP BY 1
),
food_entities AS (
    SELECT e.origin_res12, f.entity_idx, MIN(e.travel_time_sec) AS tt_sec, MAX(f.entity_weight) AS entity_weight
    FROM tmp_tt_all_edges e JOIN tmp_tt_entity_targets f ON e.target_res12 = f.target_res12
    WHERE e.mode = 'pedestrian' AND f.is_food_slug AND e.travel_time_sec <= {max_food_tt_s} GROUP BY 1, 2
),
grav AS (SELECT origin_res12, SUM(entity_weight * EXP(-{hansen_beta} * tt_sec))::DOUBLE AS gravity_food_walk FROM food_entities GROUP BY 1)
SELECT m.h3_res12 AS origin_res12,
    ROUND(COALESCE(c.circuity_walk, {default_circ_walk}), 3)::DOUBLE AS circuity_walk,
    ROUND(COALESCE(g.gravity_food_walk, 0.0), 3)::DOUBLE AS gravity_food_walk
FROM tmp_tt_road_magnets m LEFT JOIN circ c ON m.h3_res12 = c.origin_res12 LEFT JOIN grav g ON m.h3_res12 = g.origin_res12
WHERE m.h3_res12 IN (SELECT origin_res12 FROM tmp_tt_active_origins);
DROP TABLE IF EXISTS tmp_tt_entity_targets; DROP TABLE IF EXISTS tmp_tt_all_edges; DROP TABLE IF EXISTS tmp_tt_tgt_coords; DROP TABLE IF EXISTS tmp_tt_active_origins;
