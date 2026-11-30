-- core/sql/route_valhalla_sparse_res11/02_finalize_sparse_edges.sql
-- [REG-VAL-05], [REG-VAL-07], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Combines d=0 short-circuits with Valhalla edges and filters by per-group modal time/KNN bounds.

CREATE OR REPLACE TEMP TABLE tmp_all_candidate_edges_res11 AS
WITH combined AS (
    SELECT origin_res11::BIGINT AS origin_res11, target_res11::BIGINT AS target_res11, mode::VARCHAR AS mode,
        travel_time_sec::SMALLINT AS travel_time_sec, network_dist_m::INTEGER AS network_dist_m, TRUE::BOOLEAN AS is_short_circuit_d0
    FROM tmp_shortcircuit_d0_edges_res11
    UNION ALL
    SELECT r.origin_res11::BIGINT AS origin_res11, r.target_res11::BIGINT AS target_res11, r.mode::VARCHAR AS mode,
        LEAST({max_stored_tt_sec}, GREATEST(0, r.travel_time_sec))::SMALLINT AS travel_time_sec, GREATEST(0, r.network_dist_m)::INTEGER AS network_dist_m, FALSE::BOOLEAN AS is_short_circuit_d0
    FROM v_sparse_valhalla_raw r WHERE r.origin_res11 != r.target_res11 AND r.travel_time_sec >= 0
),
dedup AS MATERIALIZED (
    SELECT origin_res11, target_res11, mode, MIN(travel_time_sec)::SMALLINT AS travel_time_sec,
        MIN(network_dist_m)::INTEGER AS network_dist_m, BOOL_OR(is_short_circuit_d0)::BOOLEAN AS is_short_circuit_d0
    FROM combined GROUP BY 1, 2, 3
),
u_grp AS (
    SELECT anchor_res11, quota_group_slug,
        MAX(GREATEST(walk_max_s, tc_max_s))::INTEGER AS ped_max_s, MAX(bike_max_s)::INTEGER AS bike_max_s, MAX(auto_max_s)::INTEGER AS auto_max_s,
        MAX(knn_quota) FILTER (WHERE GREATEST(walk_max_s, tc_max_s) > 0)::INTEGER AS ped_knn,
        MAX(knn_quota) FILTER (WHERE bike_max_s > 0)::INTEGER AS bike_knn,
        MAX(knn_quota) FILTER (WHERE auto_max_s > 0)::INTEGER AS auto_knn
    FROM tmp_unified_entity_targets GROUP BY 1, 2
),
ent_ranked AS (
    SELECT d.origin_res11, d.target_res11, d.mode, d.travel_time_sec,
        CASE d.mode WHEN 'pedestrian' THEN u.ped_max_s WHEN 'bicycle' THEN u.bike_max_s ELSE u.auto_max_s END::INTEGER AS grp_mode_max_s,
        CASE d.mode WHEN 'pedestrian' THEN u.ped_knn WHEN 'bicycle' THEN u.bike_knn ELSE u.auto_knn END::INTEGER AS knn_quota,
        row_number() OVER (PARTITION BY d.origin_res11, d.mode, u.quota_group_slug ORDER BY d.travel_time_sec ASC, d.network_dist_m ASC, d.target_res11 ASC)::INTEGER AS tuple_rk
    FROM dedup d JOIN u_grp u ON d.target_res11 = u.anchor_res11
    WHERE (CASE d.mode WHEN 'pedestrian' THEN u.ped_max_s WHEN 'bicycle' THEN u.bike_max_s ELSE u.auto_max_s END) > 0
),
target_eval AS (
    SELECT origin_res11, target_res11, mode,
        MIN(tuple_rk)::INTEGER AS best_tuple_rk,
        BOOL_OR(travel_time_sec <= grp_mode_max_s OR tuple_rk <= knn_quota)::BOOLEAN AS is_tuple_accepted
    FROM ent_ranked GROUP BY 1, 2, 3
),
enriched AS (
    SELECT d.origin_res11, d.target_res11, d.mode, d.travel_time_sec, d.network_dist_m, d.is_short_circuit_d0,
        t.primary_slug, t.max_knn_quota,
        CASE d.mode WHEN 'pedestrian' THEN GREATEST(t.walk_max_s, t.tc_max_s) WHEN 'bicycle' THEN t.bike_max_s ELSE t.auto_max_s END::INTEGER AS mode_max_s,
        SQRT((o.x_3812 - t.x_3812)*(o.x_3812 - t.x_3812) + (o.y_3812 - t.y_3812)*(o.y_3812 - t.y_3812))::DOUBLE AS euclid_dist_m,
        COALESCE(te.best_tuple_rk, 999999)::INTEGER AS slug_rk,
        (d.is_short_circuit_d0 OR COALESCE(te.is_tuple_accepted, FALSE))::BOOLEAN AS is_accepted
    FROM dedup d
    JOIN tmp_sparse_origins o ON d.origin_res11 = o.origin_res11
    JOIN tmp_unique_target_anchors_res11 t ON d.target_res11 = t.target_res11
    LEFT JOIN target_eval te ON d.origin_res11 = te.origin_res11 AND d.target_res11 = te.target_res11 AND d.mode = te.mode
)
SELECT origin_res11, target_res11, mode, travel_time_sec, network_dist_m, is_short_circuit_d0,
    primary_slug, max_knn_quota, mode_max_s, euclid_dist_m, slug_rk, is_accepted
FROM enriched;

CREATE OR REPLACE TEMP TABLE {out_sparse_table} AS
SELECT origin_res11::BIGINT AS origin_res11, target_res11::BIGINT AS target_res11, mode::VARCHAR AS mode,
    travel_time_sec::SMALLINT AS travel_time_sec, network_dist_m::INTEGER AS network_dist_m,
    is_short_circuit_d0::BOOLEAN AS is_short_circuit_d0
FROM tmp_all_candidate_edges_res11 WHERE is_accepted;
DROP TABLE IF EXISTS tmp_sparse_iso_kept_origin_res11; DROP TABLE IF EXISTS tmp_delta_pairs_origin_res11;
