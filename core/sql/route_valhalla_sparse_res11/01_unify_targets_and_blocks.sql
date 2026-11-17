-- core/sql/route_valhalla_sparse_res11/01_unify_targets_and_blocks.sql
-- VERSION ID: 01
-- [REG-VAL-05], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] 1NF target unification (31..34), anchor_res11 mutualization & d=0 short-circuits.

CREATE OR REPLACE TEMP TABLE tmp_sparse_origins AS
SELECT
    o.origin_res11::BIGINT AS origin_res11,
    COALESCE(NULLIF(o.h3_res8, 0), h3_to_parent_macro(o.origin_res11, 8))::BIGINT AS block_res8,
    o.x_3812::DOUBLE AS x_3812,
    o.y_3812::DOUBLE AS y_3812,
    o.lon::DOUBLE AS lon,
    o.lat::DOUBLE AS lat
FROM {origins_res11_expr} o
WHERE o.origin_res11 IS NOT NULL AND o.origin_res11 > 0;

CREATE OR REPLACE TEMP TABLE tmp_unified_entity_targets AS
WITH raw_union AS (
    SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, target_res11::BIGINT AS anchor_res11,
        x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat
    FROM {targets_0d_expr}
    UNION ALL
    SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, target_res11::BIGINT AS anchor_res11,
        x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat
    FROM {targets_1d_expr}
    UNION ALL
    SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, anchor_res11::BIGINT AS anchor_res11,
        x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat
    FROM {targets_2d_s1_expr}
    UNION ALL
    SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, anchor_res11::BIGINT AS anchor_res11,
        x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat
    FROM {targets_2d_sn_expr}
)
SELECT
    u.entity_id,
    u.tuple_slug,
    u.anchor_res11,
    COALESCE(o.x_3812, u.x_3812)::DOUBLE AS x_3812,
    COALESCE(o.y_3812, u.y_3812)::DOUBLE AS y_3812,
    COALESCE(o.lon, u.lon)::DOUBLE AS lon,
    COALESCE(o.lat, u.lat)::DOUBLE AS lat,
    COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.walk_s_m), ':', 1) AS INTEGER), 0) AS walk_max_s,
    COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.walk_s_m), ':', 2) AS DOUBLE), 0.0) AS walk_max_m,
    COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.bike_s_m), ':', 1) AS INTEGER), 0) AS bike_max_s,
    COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.bike_s_m), ':', 2) AS DOUBLE), 0.0) AS bike_max_m,
    COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.tc_s_m), ':', 1) AS INTEGER), 0) AS tc_max_s,
    COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.tc_s_m), ':', 2) AS DOUBLE), 0.0) AS tc_max_m,
    COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.auto_s_m), ':', 1) AS INTEGER), 0) AS auto_max_s,
    COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.auto_s_m), ':', 2) AS DOUBLE), 0.0) AS auto_max_m,
    COALESCE(TRY_CAST(TRIM(cfg.knn_quota) AS INTEGER), 0) AS knn_quota
FROM raw_union u
JOIN tmp_cfg_routing_tuples_35 cfg ON u.tuple_slug = TRIM(cfg.tuple_slug)
LEFT JOIN tmp_sparse_origins o ON u.anchor_res11 = o.origin_res11
WHERE LOWER(TRIM(cfg.enabled)) = 'true' AND u.anchor_res11 IS NOT NULL AND u.anchor_res11 > 0;

CREATE OR REPLACE TEMP TABLE tmp_unique_target_anchors_res11 AS
SELECT
    anchor_res11::BIGINT AS target_res11,
    FIRST(tuple_slug ORDER BY knn_quota DESC, tuple_slug ASC)::VARCHAR AS primary_slug,
    FIRST(x_3812)::DOUBLE AS x_3812, FIRST(y_3812)::DOUBLE AS y_3812,
    FIRST(lon)::DOUBLE AS lon, FIRST(lat)::DOUBLE AS lat,
    MAX(walk_max_s)::INTEGER AS walk_max_s, MAX(walk_max_m)::DOUBLE AS walk_max_m,
    MAX(bike_max_s)::INTEGER AS bike_max_s, MAX(bike_max_m)::DOUBLE AS bike_max_m,
    MAX(tc_max_s)::INTEGER AS tc_max_s, MAX(tc_max_m)::DOUBLE AS tc_max_m,
    MAX(auto_max_s)::INTEGER AS auto_max_s, MAX(auto_max_m)::DOUBLE AS auto_max_m,
    MAX(knn_quota)::INTEGER AS max_knn_quota
FROM tmp_unified_entity_targets GROUP BY 1;

CREATE OR REPLACE TEMP TABLE tmp_shortcircuit_d0_edges_res11 AS
SELECT o.origin_res11, t.target_res11, 'pedestrian'::VARCHAR AS mode,
    0::SMALLINT AS travel_time_sec, 0::INTEGER AS network_dist_m, TRUE::BOOLEAN AS is_short_circuit_d0
FROM tmp_sparse_origins o JOIN tmp_unique_target_anchors_res11 t ON o.origin_res11 = t.target_res11
WHERE t.walk_max_s > 0 OR t.tc_max_s > 0
UNION ALL
SELECT o.origin_res11, t.target_res11, 'bicycle'::VARCHAR AS mode,
    0::SMALLINT AS travel_time_sec, 0::INTEGER AS network_dist_m, TRUE::BOOLEAN AS is_short_circuit_d0
FROM tmp_sparse_origins o JOIN tmp_unique_target_anchors_res11 t ON o.origin_res11 = t.target_res11
WHERE t.bike_max_s > 0
UNION ALL
SELECT o.origin_res11, t.target_res11, 'auto'::VARCHAR AS mode,
    0::SMALLINT AS travel_time_sec, 0::INTEGER AS network_dist_m, TRUE::BOOLEAN AS is_short_circuit_d0
FROM tmp_sparse_origins o JOIN tmp_unique_target_anchors_res11 t ON o.origin_res11 = t.target_res11
WHERE t.auto_max_s > 0;

CREATE OR REPLACE TEMP TABLE tmp_sparse_block_srcs_flat AS
SELECT block_res8, origin_res11, lon, lat
FROM tmp_sparse_origins
ORDER BY block_res8 ASC, origin_res11 ASC;

CREATE OR REPLACE TEMP TABLE tmp_sparse_block_tgts_flat AS
WITH blk_centers AS (
    SELECT block_res8, AVG(x_3812) AS bx, AVG(y_3812) AS by FROM tmp_sparse_origins GROUP BY 1
),
cand AS (
    SELECT bc.block_res8, t.target_res11, t.lon, t.lat, t.primary_slug, t.max_knn_quota,
        t.walk_max_s, t.walk_max_m, t.bike_max_s, t.bike_max_m, t.tc_max_s, t.tc_max_m, t.auto_max_s, t.auto_max_m,
        SQRT((t.x_3812 - bc.bx)*(t.x_3812 - bc.bx) + (t.y_3812 - bc.by)*(t.y_3812 - bc.by)) AS dist_blk_m,
        row_number() OVER (
            PARTITION BY bc.block_res8, t.primary_slug
            ORDER BY (t.x_3812 - bc.bx)*(t.x_3812 - bc.bx) + (t.y_3812 - bc.by)*(t.y_3812 - bc.by) ASC, t.target_res11 ASC
        ) AS slug_rk
    FROM blk_centers bc CROSS JOIN tmp_unique_target_anchors_res11 t
),
elig AS (
    SELECT block_res8, target_res11, lon, lat, dist_blk_m, slug_rk, max_knn_quota,
        ((walk_max_s > 0 OR tc_max_s > 0) AND (dist_blk_m <= GREATEST(walk_max_m, tc_max_m) OR slug_rk <= max_knn_quota)) AS elig_walk,
        (bike_max_s > 0 AND (dist_blk_m <= bike_max_m OR slug_rk <= max_knn_quota)) AS elig_bike,
        (auto_max_s > 0 AND (dist_blk_m <= auto_max_m OR slug_rk <= max_knn_quota)) AS elig_auto
    FROM cand
)
SELECT block_res8::BIGINT AS block_res8, target_res11::BIGINT AS target_res11, lon::DOUBLE AS lon, lat::DOUBLE AS lat,
    elig_walk::BOOLEAN AS elig_walk, elig_bike::BOOLEAN AS elig_bike, elig_auto::BOOLEAN AS elig_auto
FROM elig
WHERE elig_walk OR elig_bike OR elig_auto
QUALIFY row_number() OVER (
    PARTITION BY block_res8 ORDER BY CASE WHEN slug_rk <= max_knn_quota THEN 0 ELSE 1 END ASC, dist_blk_m ASC, target_res11 ASC
) <= {max_local_targets};
