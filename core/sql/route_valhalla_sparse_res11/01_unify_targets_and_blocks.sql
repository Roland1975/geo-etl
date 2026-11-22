-- core/sql/route_valhalla_sparse_res11/01_unify_targets_and_blocks.sql
-- VERSION ID: 11
-- [REG-VAL-05], [REG-VAL-07], [REG-VAL-08], [REG-VAL-09], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-51] 1NF target unification (31..34), quota_group_slug mutualization & d=0 short-circuits.

CREATE OR REPLACE TEMP TABLE tmp_sparse_origins AS
SELECT o.origin_res11::BIGINT AS origin_res11, COALESCE(NULLIF(o.h3_res9, 0), h3_to_parent_macro(o.origin_res11, 9))::BIGINT AS h3_res9,
    COALESCE(NULLIF(o.h3_res8, 0), h3_to_parent_macro(o.origin_res11, 8))::BIGINT AS block_res8,
    o.x_3812::DOUBLE AS x_3812, o.y_3812::DOUBLE AS y_3812, o.lon::DOUBLE AS lon, o.lat::DOUBLE AS lat
FROM {origins_res11_expr} o WHERE o.origin_res11 IS NOT NULL AND o.origin_res11 > 0;

CREATE OR REPLACE TEMP TABLE tmp_unified_entity_targets AS
WITH raw_union AS (
    SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, target_res11::BIGINT AS anchor_res11, x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat FROM {targets_0d_expr}
    UNION ALL SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, target_res11::BIGINT AS anchor_res11, x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat FROM {targets_1d_expr}
    UNION ALL SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, anchor_res11::BIGINT AS anchor_res11, x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat FROM {targets_2d_s1_expr}
    UNION ALL SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, anchor_res11::BIGINT AS anchor_res11, x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat FROM {targets_2d_sn_expr}
)
SELECT u.entity_id, u.tuple_slug, TRIM(cfg.routing_stratum)::VARCHAR AS routing_stratum, TRIM(cfg.quota_group_slug)::VARCHAR AS quota_group_slug, u.anchor_res11,
    COALESCE(o.x_3812, u.x_3812)::DOUBLE AS x_3812, COALESCE(o.y_3812, u.y_3812)::DOUBLE AS y_3812, COALESCE(o.lon, u.lon)::DOUBLE AS lon, COALESCE(o.lat, u.lat)::DOUBLE AS lat,
    COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.walk_s_m), ':', 1) AS INTEGER), 0) AS walk_max_s, COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.walk_s_m), ':', 2) AS DOUBLE), 0.0) AS walk_max_m,
    COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.bike_s_m), ':', 1) AS INTEGER), 0) AS bike_max_s, COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.bike_s_m), ':', 2) AS DOUBLE), 0.0) AS bike_max_m,
    COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.tc_s_m), ':', 1) AS INTEGER), 0) AS tc_max_s, COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.tc_s_m), ':', 2) AS DOUBLE), 0.0) AS tc_max_m,
    COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.auto_s_m), ':', 1) AS INTEGER), 0) AS auto_max_s, COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.auto_s_m), ':', 2) AS DOUBLE), 0.0) AS auto_max_m,
    COALESCE(TRY_CAST(TRIM(cfg.knn_quota) AS INTEGER), 0) AS knn_quota, COALESCE(TRY_CAST(TRIM(cfg.knn_safety_margin) AS INTEGER), 0) AS knn_safety_margin
FROM raw_union u JOIN tmp_cfg_routing_tuples_35 cfg ON u.tuple_slug = TRIM(cfg.tuple_slug) LEFT JOIN tmp_sparse_origins o ON u.anchor_res11 = o.origin_res11
WHERE LOWER(TRIM(cfg.enabled)) = 'true' AND TRIM(cfg.routing_stratum) IN ('STRATUM_0_DISCRETE_POLE', 'STRATUM_1_PROXIMITY_R11', 'STRATUM_2_QUARTER_R10')
  AND COALESCE(TRY_CAST(TRIM(cfg.knn_quota) AS INTEGER), 0) > 0 AND u.anchor_res11 IS NOT NULL AND u.anchor_res11 > 0;

CREATE OR REPLACE TEMP TABLE tmp_unique_target_anchors_res11 AS
SELECT anchor_res11::BIGINT AS target_res11, FIRST(tuple_slug ORDER BY knn_quota DESC, tuple_slug ASC)::VARCHAR AS primary_slug,
    FIRST(x_3812 ORDER BY entity_id ASC)::DOUBLE AS x_3812, FIRST(y_3812 ORDER BY entity_id ASC)::DOUBLE AS y_3812, FIRST(lon ORDER BY entity_id ASC)::DOUBLE AS lon, FIRST(lat ORDER BY entity_id ASC)::DOUBLE AS lat,
    MAX(walk_max_s)::INTEGER AS walk_max_s, MAX(walk_max_m)::DOUBLE AS walk_max_m, MAX(bike_max_s)::INTEGER AS bike_max_s, MAX(bike_max_m)::DOUBLE AS bike_max_m,
    MAX(tc_max_s)::INTEGER AS tc_max_s, MAX(tc_max_m)::DOUBLE AS tc_max_m, MAX(auto_max_s)::INTEGER AS auto_max_s, MAX(auto_max_m)::DOUBLE AS auto_max_m, MAX(knn_quota)::INTEGER AS max_knn_quota
FROM tmp_unified_entity_targets GROUP BY 1;

CREATE OR REPLACE TEMP TABLE tmp_shortcircuit_d0_edges_res11 AS
SELECT o.origin_res11, t.target_res11, 'pedestrian'::VARCHAR AS mode, 0::SMALLINT AS travel_time_sec, 0::INTEGER AS network_dist_m, TRUE::BOOLEAN AS is_short_circuit_d0
FROM tmp_sparse_origins o JOIN tmp_unique_target_anchors_res11 t ON o.origin_res11 = t.target_res11 WHERE t.walk_max_s > 0 OR t.tc_max_s > 0
UNION ALL SELECT o.origin_res11, t.target_res11, 'bicycle'::VARCHAR AS mode, 0::SMALLINT AS travel_time_sec, 0::INTEGER AS network_dist_m, TRUE::BOOLEAN AS is_short_circuit_d0
FROM tmp_sparse_origins o JOIN tmp_unique_target_anchors_res11 t ON o.origin_res11 = t.target_res11 WHERE t.bike_max_s > 0
UNION ALL SELECT o.origin_res11, t.target_res11, 'auto'::VARCHAR AS mode, 0::SMALLINT AS travel_time_sec, 0::INTEGER AS network_dist_m, TRUE::BOOLEAN AS is_short_circuit_d0
FROM tmp_sparse_origins o JOIN tmp_unique_target_anchors_res11 t ON o.origin_res11 = t.target_res11 WHERE t.auto_max_s > 0;

CREATE OR REPLACE TEMP TABLE tmp_sparse_block_srcs_flat AS
SELECT block_res8, origin_res11, lon, lat FROM tmp_sparse_origins ORDER BY block_res8 ASC, origin_res11 ASC;

CREATE OR REPLACE TEMP TABLE tmp_sparse_blk_knn_cands AS
WITH blk_centers AS (
    SELECT block_res8, AVG(x_3812) AS bx, AVG(y_3812) AS by, AVG(lat) AS b_lat, AVG(lon) AS b_lon,
        CAST(FLOOR(AVG(lat) / 0.12) AS INTEGER) AS gx, CAST(FLOOR(AVG(lon) / 0.18) AS INTEGER) AS gy FROM tmp_sparse_origins GROUP BY 1
),
blk_grid AS (SELECT bc.block_res8, bc.bx, bc.by, bc.b_lat, bc.b_lon, bc.gx + dx.x AS gx, bc.gy + dy.y AS gy FROM blk_centers bc, (VALUES (-1), (0), (1)) dx(x), (VALUES (-1), (0), (1)) dy(y)),
grp_cnt AS (SELECT quota_group_slug, COUNT(*) AS n_anchors FROM tmp_unified_entity_targets GROUP BY 1),
u_prep AS (
    SELECT u.*, (COUNT(*) OVER (PARTITION BY u.quota_group_slug, u.entity_id) = 1) AS is_single_anc,
        (g.n_anchors <= 50) AS is_rare_grp, CAST(FLOOR(u.lat / 0.12) AS INTEGER) AS gx, CAST(FLOOR(u.lon / 0.18) AS INTEGER) AS gy
    FROM tmp_unified_entity_targets u JOIN grp_cnt g USING (quota_group_slug)
),
raw_cands AS (
    SELECT bc.block_res8, u.routing_stratum, u.quota_group_slug, u.tuple_slug, u.entity_id, u.anchor_res11::BIGINT AS target_res11,
        u.lon, u.lat, (u.walk_max_s > 0 OR u.tc_max_s > 0) AS elig_walk, (u.bike_max_s > 0) AS elig_bike, (u.auto_max_s > 0) AS elig_auto,
        u.knn_quota, u.knn_safety_margin, u.is_single_anc, (u.x_3812 - bc.bx)*(u.x_3812 - bc.bx) + (u.y_3812 - bc.by)*(u.y_3812 - bc.by) AS d2
    FROM blk_grid bc JOIN u_prep u ON NOT u.is_rare_grp AND u.gx = bc.gx AND u.gy = bc.gy
    WHERE ABS(u.lat - bc.b_lat) <= 0.35 AND ABS(u.lon - bc.b_lon) <= 0.50 AND ((u.x_3812 - bc.bx)*(u.x_3812 - bc.bx) + (u.y_3812 - bc.by)*(u.y_3812 - bc.by)) <= {max_auto_d2}
    UNION ALL
    SELECT bc.block_res8, u.routing_stratum, u.quota_group_slug, u.tuple_slug, u.entity_id, u.anchor_res11::BIGINT AS target_res11,
        u.lon, u.lat, (u.walk_max_s > 0 OR u.tc_max_s > 0) AS elig_walk, (u.bike_max_s > 0) AS elig_bike, (u.auto_max_s > 0) AS elig_auto,
        u.knn_quota, u.knn_safety_margin, u.is_single_anc, (u.x_3812 - bc.bx)*(u.x_3812 - bc.bx) + (u.y_3812 - bc.by)*(u.y_3812 - bc.by) AS d2
    FROM blk_centers bc JOIN u_prep u ON u.is_rare_grp AND ((u.x_3812 - bc.bx)*(u.x_3812 - bc.bx) + (u.y_3812 - bc.by)*(u.y_3812 - bc.by)) <= {max_auto_d2}
)
SELECT * FROM raw_cands WHERE is_single_anc
UNION ALL SELECT * FROM raw_cands WHERE NOT is_single_anc QUALIFY row_number() OVER (PARTITION BY block_res8, quota_group_slug, entity_id ORDER BY d2 ASC, target_res11 ASC) = 1;

CREATE OR REPLACE TEMP TABLE tmp_sparse_block_tgts_flat AS
WITH dedup_grp_anchor AS (SELECT * FROM tmp_sparse_blk_knn_cands QUALIFY row_number() OVER (PARTITION BY block_res8, quota_group_slug, target_res11 ORDER BY d2 ASC, entity_id ASC) = 1),
knn_ranked AS (SELECT *, row_number() OVER (PARTITION BY block_res8, quota_group_slug ORDER BY d2 ASC, target_res11 ASC)::INTEGER AS rk FROM dedup_grp_anchor),
knn_per_group AS (SELECT * FROM knn_ranked WHERE rk <= knn_quota + LEAST(knn_safety_margin, {valhalla_fetch_margin_cap}))
SELECT block_res8::BIGINT AS block_res8, target_res11::BIGINT AS target_res11, FIRST(lon ORDER BY d2 ASC, target_res11 ASC, entity_id ASC)::DOUBLE AS lon, FIRST(lat ORDER BY d2 ASC, target_res11 ASC, entity_id ASC)::DOUBLE AS lat,
    BOOL_OR(elig_walk AND d2 <= {max_walk_d2})::BOOLEAN AS elig_walk, BOOL_OR(elig_bike AND d2 <= {max_bike_d2})::BOOLEAN AS elig_bike, BOOL_OR(elig_auto AND d2 <= {max_auto_d2})::BOOLEAN AS elig_auto,
    BOOL_OR(elig_walk AND d2 <= {max_walk_d2} AND rk <= knn_quota)::BOOLEAN AS is_knn_core_walk,
    BOOL_OR(elig_bike AND d2 <= {max_bike_d2} AND rk <= knn_quota)::BOOLEAN AS is_knn_core_bike,
    BOOL_OR(elig_auto AND d2 <= {max_auto_d2} AND rk <= knn_quota)::BOOLEAN AS is_knn_core_auto
FROM knn_per_group GROUP BY 1, 2
HAVING BOOL_OR(elig_walk AND d2 <= {max_walk_d2}) OR BOOL_OR(elig_bike AND d2 <= {max_bike_d2}) OR BOOL_OR(elig_auto AND d2 <= {max_auto_d2})
ORDER BY block_res8 ASC, MIN(d2) ASC, target_res11 ASC;
