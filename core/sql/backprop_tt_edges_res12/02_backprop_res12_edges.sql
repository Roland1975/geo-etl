-- core/sql/backprop_tt_edges_res12/02_backprop_res12_edges.sql
-- [REG-VAL-05], [REG-VAL-07], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Vectorized Res 11/9 -> Res 12 backpropagation, auto-only ONEWAY penalty & transit synthesis.

CREATE OR REPLACE TEMP TABLE tmp_bp_res11_edges AS
WITH r11_parents AS (
    SELECT DISTINCT origin_res11::BIGINT AS origin_res11,
        COALESCE(NULLIF(h3_res9, 0), h3_to_parent_macro(origin_res11, 9))::BIGINT AS parent_res9
    FROM {origin_map_expr} WHERE origin_res11 IS NOT NULL AND origin_res11 > 0 AND origin_res11 BETWEEN {o11_lo} AND {o11_hi}
),
d0_targets AS (
    SELECT target_res11, MAX(GREATEST(walk_max_s, tc_max_s)) > 0 AS e_walk, MAX(bike_max_s) > 0 AS e_bike, MAX(auto_max_s) > 0 AS e_auto
    FROM tmp_bp_target_nodes GROUP BY 1
),
combined_r11 AS (
    SELECT s.origin_res11::BIGINT AS origin_res11, s.target_res11::BIGINT AS target_res11,
        s.mode::VARCHAR AS mode, s.travel_time_sec::SMALLINT AS travel_time_sec, s.network_dist_m::INTEGER AS network_dist_m
    FROM {sparse_edges_expr} s SEMI JOIN r11_parents rp ON s.origin_res11 = rp.origin_res11
    WHERE s.origin_res11 BETWEEN {o11_lo} AND {o11_hi} AND s.travel_time_sec >= 0
    UNION ALL
    SELECT rp.origin_res11::BIGINT AS origin_res11, m.target_res11::BIGINT AS target_res11,
        m.mode::VARCHAR AS mode, m.travel_time_sec::SMALLINT AS travel_time_sec, m.network_dist_m::INTEGER AS network_dist_m
    FROM {macro_edges_expr} m JOIN r11_parents rp ON m.parent_res9 = rp.parent_res9
    WHERE m.travel_time_sec >= 0
    UNION ALL
    SELECT rp.origin_res11, dt.target_res11, 'pedestrian'::VARCHAR, 0::SMALLINT, 0::INTEGER FROM r11_parents rp JOIN d0_targets dt ON rp.origin_res11 = dt.target_res11 WHERE dt.e_walk
    UNION ALL
    SELECT rp.origin_res11, dt.target_res11, 'bicycle'::VARCHAR, 0::SMALLINT, 0::INTEGER FROM r11_parents rp JOIN d0_targets dt ON rp.origin_res11 = dt.target_res11 WHERE dt.e_bike
    UNION ALL
    SELECT rp.origin_res11, dt.target_res11, 'auto'::VARCHAR, 0::SMALLINT, 0::INTEGER FROM r11_parents rp JOIN d0_targets dt ON rp.origin_res11 = dt.target_res11 WHERE dt.e_auto
)
SELECT origin_res11, target_res11, mode,
    MIN(travel_time_sec)::SMALLINT AS travel_time_sec, MIN(network_dist_m)::INTEGER AS network_dist_m
FROM combined_r11 GROUP BY 1, 2, 3;

CREATE OR REPLACE TABLE {out_edges_table} AS
WITH base_res12 AS (
    SELECT
        om.h3_res12::BIGINT AS origin_res12, t.target_res12::BIGINT AS target_res12, e.mode::VARCHAR AS mode,
        LEAST({max_stored_tt_sec}, GREATEST(0, e.travel_time_sec + CAST(ROUND(
            (COALESCE(om.d_orig_offset_m, 0.0) * CASE WHEN e.mode = 'auto' AND COALESCE(om.flow_direction, 'TWOWAY') IN ('ONEWAY_FWD', 'ONEWAY_REV') THEN {oneway_detour_factor} ELSE 1.0 END + t.min_tgt_offset_m)
            / CASE e.mode WHEN 'pedestrian' THEN {offset_walk_mps} WHEN 'bicycle' THEN {offset_bike_mps} ELSE {offset_auto_mps} END
        ) AS INTEGER)))::SMALLINT AS travel_time_sec,
        GREATEST(0, e.network_dist_m + CAST(ROUND(
            COALESCE(om.d_orig_offset_m, 0.0) * CASE WHEN e.mode = 'auto' AND COALESCE(om.flow_direction, 'TWOWAY') IN ('ONEWAY_FWD', 'ONEWAY_REV') THEN {oneway_detour_factor} ELSE 1.0 END + t.min_tgt_offset_m
        ) AS INTEGER))::INTEGER AS network_dist_m
    FROM {origin_map_expr} om
    JOIN tmp_bp_res11_edges e ON om.origin_res11 = e.origin_res11
    JOIN tmp_bp_target_nodes t ON e.target_res11 = t.target_res11
    WHERE om.h3_res12 IS NOT NULL AND om.h3_res12 > 0 AND om.h3_res12 BETWEEN {r12_lo} AND {r12_hi}
      AND (CASE e.mode WHEN 'pedestrian' THEN t.walk_max_s WHEN 'bicycle' THEN t.bike_max_s ELSE t.auto_max_s END) > 0
),
transit_synth AS (
    SELECT
        om.h3_res12::BIGINT AS origin_res12, t.target_res12::BIGINT AS target_res12, 'transit'::VARCHAR AS mode,
        LEAST({max_stored_tt_sec}, GREATEST(0, LEAST(
            e.travel_time_sec + CAST(ROUND((COALESCE(om.d_orig_offset_m, 0.0) + t.min_tgt_offset_m) / {offset_walk_mps}) AS INTEGER),
            COALESCE(LEAST(
                sa.min_tram_rail_walk_s + CAST(ROUND((COALESCE(om.d_orig_offset_m, 0.0) + t.min_tgt_offset_m) / {offset_walk_mps}) AS INTEGER)
                + {transit_wait_penalty_sec} + CAST(ROUND(e.network_dist_m / {transit_tram_rail_speed_mps}) AS INTEGER),
                sa.min_bus_walk_s + CAST(ROUND((COALESCE(om.d_orig_offset_m, 0.0) + t.min_tgt_offset_m) / {offset_walk_mps}) AS INTEGER)
                + {transit_wait_penalty_sec} + CAST(ROUND(e.network_dist_m / {transit_bus_speed_mps}) AS INTEGER)
            ), e.travel_time_sec + CAST(ROUND((COALESCE(om.d_orig_offset_m, 0.0) + t.min_tgt_offset_m) / {offset_walk_mps}) AS INTEGER))
        )))::SMALLINT AS travel_time_sec,
        GREATEST(0, e.network_dist_m + CAST(ROUND(COALESCE(om.d_orig_offset_m, 0.0) + t.min_tgt_offset_m) AS INTEGER))::INTEGER AS network_dist_m
    FROM {origin_map_expr} om
    JOIN tmp_bp_res11_edges e ON om.origin_res11 = e.origin_res11
    JOIN tmp_bp_target_nodes t ON e.target_res11 = t.target_res11
    LEFT JOIN tmp_bp_origin_stop_access sa ON om.origin_res11 = sa.origin_res11
    WHERE {enable_transit_synthesis_sql} AND e.mode = 'pedestrian' AND t.tc_max_s > 0 AND om.h3_res12 IS NOT NULL AND om.h3_res12 > 0 AND om.h3_res12 BETWEEN {r12_lo} AND {r12_hi}
),
raw_res12 AS (
    SELECT origin_res12, target_res12, mode, travel_time_sec, network_dist_m FROM base_res12
    UNION ALL
    SELECT origin_res12, target_res12, mode, travel_time_sec, network_dist_m FROM transit_synth
),
all_res12 AS MATERIALIZED (
    SELECT origin_res12, target_res12, mode,
        MIN(travel_time_sec)::SMALLINT AS travel_time_sec, MIN(network_dist_m)::INTEGER AS network_dist_m
    FROM raw_res12
    GROUP BY 1, 2, 3
),
ranked_res12 AS (
    SELECT a.origin_res12, a.target_res12, a.mode, a.travel_time_sec,
        CASE a.mode WHEN 'pedestrian' THEN q.walk_max_s WHEN 'bicycle' THEN q.bike_max_s WHEN 'transit' THEN q.tc_max_s ELSE q.auto_max_s END::INTEGER AS tuple_mode_max_s,
        q.knn_quota AS tuple_knn_quota,
        row_number() OVER (PARTITION BY a.origin_res12, a.mode, q.quota_group_slug ORDER BY a.travel_time_sec ASC, a.network_dist_m ASC, a.target_res12 ASC)::INTEGER AS slug_rk
    FROM all_res12 a
    JOIN tmp_bp_tuple_quotas q ON a.target_res12 = q.target_res12
    WHERE (CASE a.mode WHEN 'pedestrian' THEN q.walk_max_s WHEN 'bicycle' THEN q.bike_max_s WHEN 'transit' THEN q.tc_max_s ELSE q.auto_max_s END) > 0
),
accepted_keys AS (
    SELECT origin_res12, target_res12, mode FROM ranked_res12 WHERE travel_time_sec <= LEAST(tuple_mode_max_s, {max_edge_tt_sec}) OR slug_rk <= tuple_knn_quota
)
SELECT
    a.origin_res12::BIGINT AS origin_res12, a.target_res12::BIGINT AS target_res12, a.mode::VARCHAR AS mode,
    a.travel_time_sec::SMALLINT AS travel_time_sec, a.network_dist_m::INTEGER AS network_dist_m
FROM all_res12 a
SEMI JOIN accepted_keys k ON a.origin_res12 = k.origin_res12 AND a.target_res12 = k.target_res12 AND a.mode = k.mode
ORDER BY a.origin_res12 ASC, a.target_res12 ASC, a.mode ASC;
DROP TABLE IF EXISTS tmp_bp_enriched_targets; DROP TABLE IF EXISTS tmp_bp_target_nodes; DROP TABLE IF EXISTS tmp_bp_tuple_quotas; DROP TABLE IF EXISTS tmp_bp_origin_stop_access; DROP TABLE IF EXISTS tmp_bp_origins_r11;
