-- core/sql/probe_regional_macro_routes/02_finalize_macro_edges.sql
-- [REG-VAL-05], [REG-VAL-06], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Materializes macro_edges_res9 and transit_hub_probes_res9 sorted by parent_res9.

CREATE OR REPLACE TABLE {out_macro_edges_table} AS
WITH d0_pairs AS (
    SELECT p.parent_res9, p.origin_res11, t.target_res11, 'pedestrian'::VARCHAR AS mode, 0::SMALLINT AS travel_time_sec, 0::INTEGER AS network_dist_m
    FROM tmp_macro_sampled_parents p JOIN tmp_macro_unique_targets t ON p.origin_res11 = t.target_res11 WHERE t.elig_walk
    UNION ALL
    SELECT p.parent_res9, p.origin_res11, t.target_res11, 'bicycle'::VARCHAR AS mode, 0::SMALLINT AS travel_time_sec, 0::INTEGER AS network_dist_m
    FROM tmp_macro_sampled_parents p JOIN tmp_macro_unique_targets t ON p.origin_res11 = t.target_res11 WHERE t.elig_bike
    UNION ALL
    SELECT p.parent_res9, p.origin_res11, t.target_res11, 'auto'::VARCHAR AS mode, 0::SMALLINT AS travel_time_sec, 0::INTEGER AS network_dist_m
    FROM tmp_macro_sampled_parents p JOIN tmp_macro_unique_targets t ON p.origin_res11 = t.target_res11 WHERE t.elig_auto
),
raw_pairs AS (
    SELECT parent_res9, origin_res11, target_res11, mode, travel_time_sec, network_dist_m FROM d0_pairs
    UNION ALL
    SELECT p.parent_res9, p.origin_res11, r.target_res11::BIGINT AS target_res11, r.mode::VARCHAR AS mode,
        LEAST({max_stored_tt_sec}, GREATEST(0, r.travel_time_sec))::SMALLINT AS travel_time_sec, GREATEST(0, r.network_dist_m)::INTEGER AS network_dist_m
    FROM v_macro_valhalla_raw r JOIN tmp_macro_sampled_parents p ON r.parent_res9 = p.parent_res9 WHERE p.origin_res11 != r.target_res11 AND r.travel_time_sec >= 0
),
dedup_anchor AS (
    SELECT parent_res9, origin_res11, target_res11, mode, MIN(travel_time_sec)::SMALLINT AS travel_time_sec, MIN(network_dist_m)::INTEGER AS network_dist_m
    FROM raw_pairs GROUP BY 1, 2, 3, 4
)
SELECT a.parent_res9::BIGINT AS parent_res9, a.origin_res11::BIGINT AS origin_res11, a.target_res11::BIGINT AS target_res11,
    e.macro_cat::VARCHAR AS macro_cat, e.tuple_slug::VARCHAR AS tuple_slug, e.entity_id::VARCHAR AS entity_id,
    a.mode::VARCHAR AS mode, a.travel_time_sec::SMALLINT AS travel_time_sec, a.network_dist_m::INTEGER AS network_dist_m
FROM dedup_anchor a JOIN tmp_macro_entity_targets e ON a.target_res11 = e.target_res11
WHERE (a.mode = 'pedestrian' AND e.elig_walk) OR (a.mode = 'bicycle' AND e.elig_bike) OR (a.mode = 'auto' AND e.elig_auto)
ORDER BY a.parent_res9 ASC, a.target_res11 ASC, a.mode ASC, e.entity_id ASC;

CREATE OR REPLACE TABLE {out_probes_table} AS
WITH stops_grid AS (
    SELECT t.tuple_slug, t.x_3812, t.y_3812, CAST(FLOOR(t.x_3812 / {stop_access_grid_m}) AS INTEGER) AS gx, CAST(FLOOR(t.y_3812 / {stop_access_grid_m}) AS INTEGER) AS gy
    FROM {targets_0d_expr} t WHERE starts_with(t.tuple_slug, 'stop_')
),
parents_grid AS (
    SELECT p.parent_res9, p.x_3812, p.y_3812, CAST(FLOOR(p.x_3812 / {stop_access_grid_m}) AS INTEGER) + dx.x AS gx, CAST(FLOOR(p.y_3812 / {stop_access_grid_m}) AS INTEGER) + dy.y AS gy
    FROM tmp_macro_sampled_parents p, (VALUES (-1), (0), (1)) dx(x), (VALUES (-1), (0), (1)) dy(y)
),
stop_access AS (
    SELECT p.parent_res9,
        MIN(SQRT((p.x_3812 - t.x_3812)*(p.x_3812 - t.x_3812) + (p.y_3812 - t.y_3812)*(p.y_3812 - t.y_3812)) / {offset_walk_mps})
            FILTER (WHERE SPLIT_PART(t.tuple_slug, '__', 2) IN (SELECT DISTINCT TRIM(g.stop_label) FROM tmp_cfg_gtfs_route_types_36 g WHERE LOWER(TRIM(g.enabled)) = 'true' AND starts_with(LOWER(TRIM(g.category)), 'heavy_'))) AS walk_tram_s,
        MIN(SQRT((p.x_3812 - t.x_3812)*(p.x_3812 - t.x_3812) + (p.y_3812 - t.y_3812)*(p.y_3812 - t.y_3812)) / {offset_walk_mps})
            FILTER (WHERE SPLIT_PART(t.tuple_slug, '__', 2) IN (SELECT DISTINCT TRIM(g.stop_label) FROM tmp_cfg_gtfs_route_types_36 g WHERE LOWER(TRIM(g.enabled)) = 'true' AND LOWER(TRIM(g.category)) = 'surface_bus')) AS walk_bus_s
    FROM parents_grid p JOIN stops_grid t ON p.gx = t.gx AND p.gy = t.gy GROUP BY 1
),
synthesized AS (
    SELECT p.parent_res9, p.origin_res11,
        CASE
            WHEN COALESCE(tc.tt_transit_hub_s, 0) > 0 THEN tc.tt_transit_hub_s
            WHEN COALESCE(tc.tt_auto_hub_s, 0) > 0 THEN CAST(ROUND(LEAST(
                COALESCE(s.walk_tram_s, {transit_fallback_walk_sec}) + {transit_wait_penalty_sec} + COALESCE(tc.d_auto_m, tc.tt_auto_hub_s * {offset_auto_mps}) / {transit_tram_rail_speed_mps},
                COALESCE(s.walk_bus_s, {transit_fallback_walk_sec}) + {transit_wait_penalty_sec} + COALESCE(tc.d_auto_m, tc.tt_auto_hub_s * {offset_auto_mps}) / {transit_bus_speed_mps}
            )) AS INTEGER)
            ELSE {probe_fallback_tt_sec}
        END AS tt_tc_s,
        CASE WHEN COALESCE(tc.tt_auto_hub_s, 0) > 0 THEN tc.tt_auto_hub_s ELSE {probe_fallback_tt_sec} END AS tt_au_s
    FROM tmp_macro_sampled_parents p LEFT JOIN v_macro_tc_probes tc ON p.parent_res9 = tc.parent_res9 LEFT JOIN stop_access s ON p.parent_res9 = s.parent_res9
),
clamped AS (
    SELECT parent_res9::BIGINT AS parent_res9, origin_res11::BIGINT AS origin_res11,
        LEAST({max_stored_tt_sec}, GREATEST(1, tt_tc_s))::SMALLINT AS tt_transit_hub_s,
        LEAST({max_stored_tt_sec}, GREATEST(1, tt_au_s))::SMALLINT AS tt_auto_hub_s
    FROM synthesized
)
SELECT parent_res9, origin_res11, tt_transit_hub_s, tt_auto_hub_s,
    ROUND(tt_transit_hub_s::DOUBLE / GREATEST(1.0, tt_auto_hub_s::DOUBLE), 2)::DOUBLE AS tc_vs_car_ratio
FROM clamped ORDER BY parent_res9 ASC;
