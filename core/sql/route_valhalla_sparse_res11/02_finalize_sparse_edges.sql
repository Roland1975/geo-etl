-- core/sql/route_valhalla_sparse_res11/02_finalize_sparse_edges.sql
-- VERSION ID: 01
-- [REG-VAL-05], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Combines d=0 short-circuits with Valhalla edges and filters by modal time/KNN bounds.

CREATE OR REPLACE TEMP TABLE tmp_all_candidate_edges_res11 AS
WITH combined AS (
    SELECT
        origin_res11::BIGINT AS origin_res11,
        target_res11::BIGINT AS target_res11,
        mode::VARCHAR AS mode,
        travel_time_sec::SMALLINT AS travel_time_sec,
        network_dist_m::INTEGER AS network_dist_m,
        TRUE::BOOLEAN AS is_short_circuit_d0
    FROM tmp_shortcircuit_d0_edges_res11
    UNION ALL
    SELECT
        r.origin_res11::BIGINT AS origin_res11,
        r.target_res11::BIGINT AS target_res11,
        r.mode::VARCHAR AS mode,
        LEAST(32000, GREATEST(0, r.travel_time_sec))::SMALLINT AS travel_time_sec,
        GREATEST(0, r.network_dist_m)::INTEGER AS network_dist_m,
        FALSE::BOOLEAN AS is_short_circuit_d0
    FROM v_sparse_valhalla_raw r
    WHERE r.origin_res11 != r.target_res11
),
dedup AS (
    SELECT
        origin_res11,
        target_res11,
        mode,
        MIN(travel_time_sec)::SMALLINT AS travel_time_sec,
        MIN(network_dist_m)::INTEGER AS network_dist_m,
        BOOL_OR(is_short_circuit_d0)::BOOLEAN AS is_short_circuit_d0
    FROM combined
    GROUP BY 1, 2, 3
),
enriched AS (
    SELECT
        d.origin_res11,
        d.target_res11,
        d.mode,
        d.travel_time_sec,
        d.network_dist_m,
        d.is_short_circuit_d0,
        t.primary_slug,
        t.max_knn_quota,
        CASE d.mode
            WHEN 'pedestrian' THEN GREATEST(t.walk_max_s, t.tc_max_s)
            WHEN 'bicycle' THEN t.bike_max_s
            ELSE t.auto_max_s
        END::INTEGER AS mode_max_s,
        SQRT((o.x_3812 - t.x_3812)*(o.x_3812 - t.x_3812) + (o.y_3812 - t.y_3812)*(o.y_3812 - t.y_3812))::DOUBLE AS euclid_dist_m,
        row_number() OVER (
            PARTITION BY d.origin_res11, d.mode, t.primary_slug
            ORDER BY d.travel_time_sec ASC, d.network_dist_m ASC, d.target_res11 ASC
        )::INTEGER AS slug_rk
    FROM dedup d
    JOIN tmp_sparse_origins o ON d.origin_res11 = o.origin_res11
    JOIN tmp_unique_target_anchors_res11 t ON d.target_res11 = t.target_res11
)
SELECT
    origin_res11,
    target_res11,
    mode,
    travel_time_sec,
    network_dist_m,
    is_short_circuit_d0,
    primary_slug,
    max_knn_quota,
    mode_max_s,
    euclid_dist_m,
    slug_rk,
    (is_short_circuit_d0 OR travel_time_sec <= mode_max_s OR slug_rk <= max_knn_quota)::BOOLEAN AS is_accepted
FROM enriched;

CREATE OR REPLACE TABLE {out_sparse_table} AS
SELECT
    origin_res11::BIGINT AS origin_res11,
    target_res11::BIGINT AS target_res11,
    mode::VARCHAR AS mode,
    travel_time_sec::SMALLINT AS travel_time_sec,
    network_dist_m::INTEGER AS network_dist_m,
    is_short_circuit_d0::BOOLEAN AS is_short_circuit_d0
FROM tmp_all_candidate_edges_res11
WHERE is_accepted
ORDER BY origin_res11 ASC, target_res11 ASC, mode ASC;
