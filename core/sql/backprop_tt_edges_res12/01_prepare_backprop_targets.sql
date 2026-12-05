-- core/sql/backprop_tt_edges_res12/01_prepare_backprop_targets.sql
-- [REG-VAL-05], [REG-VAL-06], [REG-VAL-07], [REG-VAL-08], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] Unifies targets 31..34 into tmp_bp_target_nodes / tmp_bp_tuple_quotas and pre-computes transit stop access.

CREATE OR REPLACE TEMP TABLE tmp_bp_origins_r11 AS
SELECT o.origin_res11::BIGINT AS origin_res11, o.anchor_res12::BIGINT AS anchor_res12,
    COALESCE(NULLIF(o.h3_res9, 0), h3_to_parent_macro(o.origin_res11, 9))::BIGINT AS h3_res9,
    o.x_3812::DOUBLE AS x_3812, o.y_3812::DOUBLE AS y_3812, o.lon::DOUBLE AS lon, o.lat::DOUBLE AS lat
FROM {origins_res11_expr} o WHERE o.origin_res11 IS NOT NULL AND o.origin_res11 > 0;

CREATE OR REPLACE TEMP TABLE tmp_bp_enriched_targets AS
WITH raw_union AS (
    SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, target_res11::BIGINT AS anchor_res11,
        COALESCE(d_tgt_offset_m, 0.0)::DOUBLE AS d_tgt_offset_m, lon::DOUBLE AS lon, lat::DOUBLE AS lat
    FROM {targets_0d_expr}
    UNION ALL
    SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, target_res11::BIGINT AS anchor_res11,
        COALESCE(d_tgt_offset_m, 0.0)::DOUBLE AS d_tgt_offset_m, lon::DOUBLE AS lon, lat::DOUBLE AS lat
    FROM {targets_1d_expr}
    UNION ALL
    SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, anchor_res11::BIGINT AS anchor_res11,
        COALESCE(d_tgt_offset_m, 0.0)::DOUBLE AS d_tgt_offset_m, lon::DOUBLE AS lon, lat::DOUBLE AS lat
    FROM {targets_2d_s1_expr}
    UNION ALL
    SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, anchor_res11::BIGINT AS anchor_res11,
        COALESCE(d_tgt_offset_m, 0.0)::DOUBLE AS d_tgt_offset_m, lon::DOUBLE AS lon, lat::DOUBLE AS lat
    FROM {targets_2d_sn_expr}
)
SELECT
    u.anchor_res11 AS target_res11,
    COALESCE(NULLIF(o.anchor_res12, 0), h3_latlng_to_cell_udf(u.lat, u.lon, 12))::BIGINT AS target_res12,
    u.tuple_slug,
    TRIM(cfg.quota_group_slug)::VARCHAR AS quota_group_slug,
    u.d_tgt_offset_m,
    CAST(SPLIT_PART(TRIM(cfg.walk_s_m), ':', 1) AS INTEGER) AS walk_max_s,
    CAST(SPLIT_PART(TRIM(cfg.bike_s_m), ':', 1) AS INTEGER) AS bike_max_s,
    CAST(SPLIT_PART(TRIM(cfg.tc_s_m), ':', 1) AS INTEGER) AS tc_max_s,
    CAST(SPLIT_PART(TRIM(cfg.auto_s_m), ':', 1) AS INTEGER) AS auto_max_s,
    CAST(TRIM(cfg.knn_quota) AS INTEGER) AS knn_quota,
    (starts_with(u.tuple_slug, 'stop_') AND SPLIT_PART(u.tuple_slug, '__', 2) IN (SELECT DISTINCT TRIM(g.stop_label) FROM tmp_cfg_gtfs_route_types_37 g WHERE LOWER(TRIM(g.enabled)) = 'true' AND starts_with(LOWER(TRIM(g.category)), 'heavy_'))) AS is_tram_rail_stop,
    (starts_with(u.tuple_slug, 'stop_') AND SPLIT_PART(u.tuple_slug, '__', 2) IN (SELECT DISTINCT TRIM(g.stop_label) FROM tmp_cfg_gtfs_route_types_37 g WHERE LOWER(TRIM(g.enabled)) = 'true' AND LOWER(TRIM(g.category)) = 'surface_bus')) AS is_bus_stop
FROM raw_union u
JOIN tmp_cfg_routing_tuples_37 cfg ON u.tuple_slug = TRIM(cfg.tuple_slug)
LEFT JOIN tmp_bp_origins_r11 o ON u.anchor_res11 = o.origin_res11
WHERE LOWER(TRIM(cfg.enabled)) = 'true' AND TRIM(cfg.routing_stratum) != 'STRATUM_0_NON_ROUTED'
  AND CAST(TRIM(cfg.knn_quota) AS INTEGER) > 0
  AND u.anchor_res11 IS NOT NULL AND u.anchor_res11 > 0
  AND COALESCE(NULLIF(o.anchor_res12, 0), h3_latlng_to_cell_udf(u.lat, u.lon, 12)) > 0;

CREATE OR REPLACE TEMP TABLE tmp_bp_target_nodes AS
SELECT target_res11, target_res12, FIRST(tuple_slug ORDER BY knn_quota DESC, tuple_slug ASC)::VARCHAR AS primary_slug,
    MIN(d_tgt_offset_m)::DOUBLE AS min_tgt_offset_m, MAX(walk_max_s)::INTEGER AS walk_max_s, MAX(bike_max_s)::INTEGER AS bike_max_s,
    MAX(tc_max_s)::INTEGER AS tc_max_s, MAX(auto_max_s)::INTEGER AS auto_max_s, MAX(knn_quota)::INTEGER AS max_knn_quota,
    BOOL_OR(is_tram_rail_stop)::BOOLEAN AS is_tram_rail_stop, BOOL_OR(is_bus_stop)::BOOLEAN AS is_bus_stop
FROM tmp_bp_enriched_targets GROUP BY 1, 2;

CREATE OR REPLACE TEMP TABLE tmp_bp_tuple_quotas AS
SELECT target_res12, quota_group_slug, FIRST(tuple_slug ORDER BY knn_quota DESC, tuple_slug ASC)::VARCHAR AS tuple_slug,
    MAX(walk_max_s)::INTEGER AS walk_max_s, MAX(bike_max_s)::INTEGER AS bike_max_s,
    MAX(tc_max_s)::INTEGER AS tc_max_s, MAX(auto_max_s)::INTEGER AS auto_max_s, MAX(knn_quota)::INTEGER AS knn_quota
FROM tmp_bp_enriched_targets GROUP BY 1, 2;

CREATE OR REPLACE TEMP TABLE tmp_bp_origin_stop_access AS
WITH ped_stop_edges AS (
    SELECT s.origin_res11::BIGINT AS origin_res11, s.travel_time_sec::SMALLINT AS travel_time_sec, t.min_tgt_offset_m, t.is_tram_rail_stop, t.is_bus_stop
    FROM {sparse_edges_expr} s JOIN tmp_bp_target_nodes t ON s.target_res11 = t.target_res11
    WHERE s.mode = 'pedestrian' AND s.travel_time_sec >= 0 AND (t.is_tram_rail_stop OR t.is_bus_stop)
    UNION ALL
    SELECT o.origin_res11::BIGINT AS origin_res11, 0::SMALLINT AS travel_time_sec, t.min_tgt_offset_m, t.is_tram_rail_stop, t.is_bus_stop
    FROM tmp_bp_origins_r11 o JOIN tmp_bp_target_nodes t ON o.origin_res11 = t.target_res11
    WHERE (t.walk_max_s > 0 OR t.tc_max_s > 0) AND (t.is_tram_rail_stop OR t.is_bus_stop)
)
SELECT origin_res11,
    MIN(travel_time_sec + CAST(ROUND(min_tgt_offset_m / {offset_walk_mps}) AS SMALLINT)) FILTER (WHERE is_tram_rail_stop)::SMALLINT AS min_tram_rail_walk_s,
    MIN(travel_time_sec + CAST(ROUND(min_tgt_offset_m / {offset_walk_mps}) AS SMALLINT)) FILTER (WHERE is_bus_stop)::SMALLINT AS min_bus_walk_s
FROM ped_stop_edges GROUP BY 1;
