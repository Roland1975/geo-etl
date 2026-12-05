-- core/sql/infra_build_routing_pillars/03_transit_probes_iso60.sql
-- [REG-VAL-06], [REG-VAL-07], [REG-VAL-09], [REG-VAL-11], [GLOBAL-ARC-45], [GLOBAL-ARC-49], [GLOBAL-ARC-50] & [GLOBAL-ARC-51]
-- INFRA Stage 50 Pass 4: Intrinsic block_res8 -> parent_res9 transit probes guided by iso_transit(60m) & macro auto reuse.

CREATE TEMP TABLE IF NOT EXISTS tmp_infra_wave_origins (origin_res11 BIGINT, h3_res9 BIGINT, block_res8 BIGINT, h3_res6 BIGINT, road_class VARCHAR, flow_direction VARCHAR, is_true_intersection BOOLEAN, n_child_res12 SMALLINT, x_3812 DOUBLE, y_3812 DOUBLE, lon DOUBLE, lat DOUBLE);
CREATE TEMP TABLE IF NOT EXISTS tmp_infra_macro_all_targets (entity_id VARCHAR, quota_group_slug VARCHAR, target_res11 BIGINT, target_res9 BIGINT, h3_res6 BIGINT, is_dense_grp BOOLEAN, x_3812 DOUBLE, y_3812 DOUBLE, lon DOUBLE, lat DOUBLE, knn_quota INTEGER, knn_safety_margin INTEGER, elig_walk BOOLEAN, elig_bike BOOLEAN, elig_auto BOOLEAN);
CREATE TEMP TABLE IF NOT EXISTS tmp_infra_macro_radii (tier_idx INTEGER, radius_m DOUBLE);
CREATE TEMP TABLE IF NOT EXISTS tmp_infra_wave_macro_auto (parent_res9 BIGINT, target_res11 BIGINT, travel_time_sec SMALLINT, network_dist_m INTEGER);
CREATE TEMP TABLE IF NOT EXISTS tmp_infra_probe_iso_tc60 (origin_r9 BIGINT, target_r9 BIGINT);
CREATE TEMP TABLE IF NOT EXISTS tmp_infra_probe_http_res (parent_res9 BIGINT, hub_res11 BIGINT, http_tc_s INTEGER, http_auto_s INTEGER, http_d_auto_m INTEGER);

CREATE OR REPLACE TEMP TABLE tmp_infra_probe_parents AS
WITH ranked_p AS (
    SELECT COALESCE(NULLIF(o.h3_res9, 0), h3_to_parent_macro(o.origin_res11, 9))::BIGINT AS parent_res9, COALESCE(NULLIF(o.block_res8, 0), h3_to_parent_macro(o.origin_res11, 8))::BIGINT AS block_res8,
        o.origin_res11::BIGINT AS origin_res11, COALESCE(o.n_child_res12, 1)::SMALLINT AS n_child_res12, o.x_3812::DOUBLE AS x_3812, o.y_3812::DOUBLE AS y_3812, o.lon::DOUBLE AS lon, o.lat::DOUBLE AS lat,
        CASE WHEN UPPER(COALESCE(o.flow_direction, 'TWOWAY')) != 'PEDESTRIAN_ONLY' AND LOWER(TRIM(rm.is_habitable_magnet)) = 'true' AND CAST(TRIM(rm.class_prio) AS INTEGER) BETWEEN 1 AND 4 THEN 0
             WHEN UPPER(COALESCE(o.flow_direction, 'TWOWAY')) != 'PEDESTRIAN_ONLY' AND LOWER(TRIM(rm.is_habitable_magnet)) = 'true' AND CAST(TRIM(rm.class_prio) AS INTEGER) = 5 THEN 1
             WHEN UPPER(COALESCE(o.flow_direction, 'TWOWAY')) != 'PEDESTRIAN_ONLY' AND rm.road_class IS NOT NULL AND CAST(TRIM(rm.default_speed_kmh) AS INTEGER) >= 15 THEN 2 ELSE 3 END AS auto_tier,
        CASE WHEN UPPER(COALESCE(o.flow_direction, 'TWOWAY')) = 'TWOWAY' THEN 0 WHEN UPPER(COALESCE(o.flow_direction, '')) IN ('ONEWAY_FWD', 'ONEWAY_REV') THEN 1 ELSE 2 END AS flow_tier,
        CASE WHEN o.is_true_intersection THEN 0 ELSE 1 END AS int_tier
    FROM tmp_infra_wave_origins o LEFT JOIN tmp_cfg_road_magnets_36 rm ON LOWER(COALESCE(o.road_class, '')) = LOWER(TRIM(rm.road_class)) WHERE o.origin_res11 > 0
)
SELECT parent_res9, block_res8, origin_res11, (auto_tier <= 2)::BOOLEAN AS is_auto_routable, n_child_res12, x_3812, y_3812, lon, lat
FROM ranked_p QUALIFY row_number() OVER (PARTITION BY parent_res9 ORDER BY auto_tier ASC, flow_tier ASC, int_tier ASC, n_child_res12 DESC, origin_res11 ASC) = 1 ORDER BY parent_res9 ASC;

CREATE OR REPLACE TEMP TABLE tmp_infra_probe_reps AS
SELECT parent_res9, block_res8, is_auto_routable, n_child_res12, x_3812, y_3812, lon, lat FROM tmp_infra_probe_parents
QUALIFY row_number() OVER (PARTITION BY block_res8 ORDER BY is_auto_routable DESC, n_child_res12 DESC, parent_res9 ASC) = 1 ORDER BY block_res8 ASC, parent_res9 ASC;

CREATE OR REPLACE TEMP TABLE tmp_infra_probe_plan AS
WITH rad AS (SELECT COALESCE(MAX(radius_m) FILTER (WHERE tier_idx = 1), 15000.0) AS r1, COALESCE(MAX(radius_m) FILTER (WHERE tier_idx = 2), 30000.0) AS r2, COALESCE(MAX(radius_m) FILTER (WHERE tier_idx = 3), 45000.0) AS r3, 1 AS _k FROM tmp_infra_macro_radii),
hubs AS (
    SELECT t.target_res11, t.target_res9, t.quota_group_slug, t.x_3812, t.y_3812, t.lon, t.lat,
        CAST(FLOOR(t.x_3812 / rd.r1) AS INTEGER) AS gx1, CAST(FLOOR(t.y_3812 / rd.r1) AS INTEGER) AS gy1, CAST(FLOOR(t.x_3812 / rd.r2) AS INTEGER) AS gx2, CAST(FLOOR(t.y_3812 / rd.r2) AS INTEGER) AS gy2,
        CAST(FLOOR(t.x_3812 / rd.r3) AS INTEGER) AS gx3, CAST(FLOOR(t.y_3812 / rd.r3) AS INTEGER) AS gy3, rd.r1, rd.r2, rd.r3
    FROM tmp_infra_macro_all_targets t JOIN rad rd ON rd._k = 1 WHERE t.quota_group_slug IN ('nms_n3_urban_core_hub', 'sncb_rail') AND t.target_res11 > 0
), reps AS (SELECT parent_res9, block_res8, x_3812, y_3812, lon, lat, 1 AS _k FROM tmp_infra_probe_reps),
h1 AS (
    SELECT r.parent_res9, h.target_res11, h.target_res9, h.quota_group_slug, h.lon, h.lat, (h.x_3812 - r.x_3812)*(h.x_3812 - r.x_3812) + (h.y_3812 - r.y_3812)*(h.y_3812 - r.y_3812) AS d2
    FROM (SELECT p.parent_res9, p.x_3812, p.y_3812, CAST(FLOOR(p.x_3812 / rd.r1) AS INTEGER) + dx.dx AS gx1, CAST(FLOOR(p.y_3812 / rd.r1) AS INTEGER) + dy.dy AS gy1 FROM reps p JOIN rad rd ON p._k = rd._k CROSS JOIN (VALUES (-1),(0),(1)) dx(dx) CROSS JOIN (VALUES (-1),(0),(1)) dy(dy)) r
    JOIN hubs h ON h.gx1 = r.gx1 AND h.gy1 = r.gy1 WHERE ((h.x_3812 - r.x_3812)*(h.x_3812 - r.x_3812) + (h.y_3812 - r.y_3812)*(h.y_3812 - r.y_3812)) > ({point_fallback_buffer_m})*({point_fallback_buffer_m}) AND ((h.x_3812 - r.x_3812)*(h.x_3812 - r.x_3812) + (h.y_3812 - r.y_3812)*(h.y_3812 - r.y_3812)) <= h.r1 * h.r1
), h2 AS (
    SELECT r.parent_res9, h.target_res11, h.target_res9, h.quota_group_slug, h.lon, h.lat, (h.x_3812 - r.x_3812)*(h.x_3812 - r.x_3812) + (h.y_3812 - r.y_3812)*(h.y_3812 - r.y_3812) AS d2
    FROM (SELECT p.parent_res9, p.x_3812, p.y_3812, CAST(FLOOR(p.x_3812 / rd.r2) AS INTEGER) + dx.dx AS gx2, CAST(FLOOR(p.y_3812 / rd.r2) AS INTEGER) + dy.dy AS gy2 FROM reps p JOIN rad rd ON p._k = rd._k ANTI JOIN (SELECT DISTINCT parent_res9 FROM h1) c1 ON p.parent_res9 = c1.parent_res9 CROSS JOIN (VALUES (-1),(0),(1)) dx(dx) CROSS JOIN (VALUES (-1),(0),(1)) dy(dy)) r
    JOIN hubs h ON h.gx2 = r.gx2 AND h.gy2 = r.gy2 WHERE ((h.x_3812 - r.x_3812)*(h.x_3812 - r.x_3812) + (h.y_3812 - r.y_3812)*(h.y_3812 - r.y_3812)) > ({point_fallback_buffer_m})*({point_fallback_buffer_m}) AND ((h.x_3812 - r.x_3812)*(h.x_3812 - r.x_3812) + (h.y_3812 - r.y_3812)*(h.y_3812 - r.y_3812)) <= h.r2 * h.r2
), h12 AS (SELECT * FROM h1 UNION ALL SELECT * FROM h2),
h3 AS (
    SELECT r.parent_res9, h.target_res11, h.target_res9, h.quota_group_slug, h.lon, h.lat, (h.x_3812 - r.x_3812)*(h.x_3812 - r.x_3812) + (h.y_3812 - r.y_3812)*(h.y_3812 - r.y_3812) AS d2
    FROM (SELECT p.parent_res9, p.x_3812, p.y_3812, CAST(FLOOR(p.x_3812 / rd.r3) AS INTEGER) + dx.dx AS gx3, CAST(FLOOR(p.y_3812 / rd.r3) AS INTEGER) + dy.dy AS gy3 FROM reps p JOIN rad rd ON p._k = rd._k ANTI JOIN (SELECT DISTINCT parent_res9 FROM h12) c2 ON p.parent_res9 = c2.parent_res9 CROSS JOIN (VALUES (-1),(0),(1)) dx(dx) CROSS JOIN (VALUES (-1),(0),(1)) dy(dy)) r
    JOIN hubs h ON h.gx3 = r.gx3 AND h.gy3 = r.gy3 WHERE ((h.x_3812 - r.x_3812)*(h.x_3812 - r.x_3812) + (h.y_3812 - r.y_3812)*(h.y_3812 - r.y_3812)) > ({point_fallback_buffer_m})*({point_fallback_buffer_m}) AND ((h.x_3812 - r.x_3812)*(h.x_3812 - r.x_3812) + (h.y_3812 - r.y_3812)*(h.y_3812 - r.y_3812)) <= h.r3 * h.r3
), best_hub AS (
    SELECT parent_res9, target_res11, target_res9, lon, lat FROM (SELECT * FROM h12 UNION ALL SELECT * FROM h3)
    QUALIFY row_number() OVER (PARTITION BY parent_res9 ORDER BY (quota_group_slug = 'nms_n3_urban_core_hub') DESC, d2 ASC, target_res11 ASC) = 1
), ma_dedup AS (SELECT parent_res9, target_res11, MIN(travel_time_sec)::INTEGER AS travel_time_sec, MIN(network_dist_m)::INTEGER AS network_dist_m FROM tmp_infra_wave_macro_auto WHERE travel_time_sec > 0 GROUP BY 1, 2),
iso_dedup AS (SELECT DISTINCT origin_r9, target_r9 FROM tmp_infra_probe_iso_tc60)
SELECT r.parent_res9::BIGINT AS parent_res9, r.block_res8::BIGINT AS block_res8, r.lon::DOUBLE AS lon, r.lat::DOUBLE AS lat, COALESCE(h.target_res11, 0)::BIGINT AS hub_res11, COALESCE(h.target_res9, 0)::BIGINT AS hub_res9,
    COALESCE(h.lon, r.lon)::DOUBLE AS hub_lon, COALESCE(h.lat, r.lat)::DOUBLE AS hub_lat, COALESCE(ma.travel_time_sec, 0)::INTEGER AS macro_tt_auto_s, COALESCE(ma.network_dist_m, 0)::INTEGER AS macro_d_auto_m, (h.target_res11 IS NOT NULL AND iso.target_r9 IS NOT NULL)::BOOLEAN AS hub_in_iso_tc60
FROM reps r LEFT JOIN best_hub h ON r.parent_res9 = h.parent_res9 LEFT JOIN ma_dedup ma ON ma.parent_res9 = r.parent_res9 AND ma.target_res11 = h.target_res11 LEFT JOIN iso_dedup iso ON iso.origin_r9 = r.parent_res9 AND iso.target_r9 = h.target_res9 ORDER BY r.parent_res9 ASC;

-- [PROBES_FINALIZE_START]
CREATE OR REPLACE TEMP TABLE tmp_infra_wave_probes_final AS
WITH stops_grid AS (SELECT t.tuple_slug, t.x_3812, t.y_3812, CAST(FLOOR(t.x_3812 / {stop_access_grid_m}) AS INTEGER) AS gx, CAST(FLOOR(t.y_3812 / {stop_access_grid_m}) AS INTEGER) AS gy FROM {out_targets_0d_table} t WHERE starts_with(t.tuple_slug, 'stop_')),
reps_grid AS (SELECT p.parent_res9, p.x_3812, p.y_3812, CAST(FLOOR(p.x_3812 / {stop_access_grid_m}) AS INTEGER) + dx.dx AS gx, CAST(FLOOR(p.y_3812 / {stop_access_grid_m}) AS INTEGER) + dy.dy AS gy FROM tmp_infra_probe_reps p CROSS JOIN (VALUES (-1),(0),(1)) dx(dx) CROSS JOIN (VALUES (-1),(0),(1)) dy(dy)),
stop_access AS (
    SELECT p.parent_res9,
        MIN(SQRT((p.x_3812 - t.x_3812)*(p.x_3812 - t.x_3812) + (p.y_3812 - t.y_3812)*(p.y_3812 - t.y_3812)) / {offset_walk_mps}) FILTER (WHERE SPLIT_PART(t.tuple_slug, '__', 2) IN (SELECT DISTINCT TRIM(g.stop_label) FROM tmp_cfg_gtfs_route_types_36 g WHERE LOWER(TRIM(g.enabled)) = 'true' AND starts_with(LOWER(TRIM(g.category)), 'heavy_'))) AS walk_tram_s,
        MIN(SQRT((p.x_3812 - t.x_3812)*(p.x_3812 - t.x_3812) + (p.y_3812 - t.y_3812)*(p.y_3812 - t.y_3812)) / {offset_walk_mps}) FILTER (WHERE SPLIT_PART(t.tuple_slug, '__', 2) IN (SELECT DISTINCT TRIM(g.stop_label) FROM tmp_cfg_gtfs_route_types_36 g WHERE LOWER(TRIM(g.enabled)) = 'true' AND LOWER(TRIM(g.category)) = 'surface_bus')) AS walk_bus_s
    FROM reps_grid p JOIN stops_grid t ON p.gx = t.gx AND p.gy = t.gy GROUP BY 1
), rep_base AS (
    SELECT p.parent_res9, p.block_res8, p.hub_res11, p.hub_in_iso_tc60, h.http_tc_s, s.walk_tram_s, s.walk_bus_s,
        LEAST({max_stored_tt_sec}, GREATEST(1, CASE WHEN COALESCE(p.macro_tt_auto_s, 0) > 0 THEN p.macro_tt_auto_s WHEN COALESCE(h.http_auto_s, 0) > 0 THEN h.http_auto_s ELSE {probe_fallback_tt_sec} END))::SMALLINT AS tt_auto_hub_s,
        GREATEST(0, COALESCE(NULLIF(p.macro_d_auto_m, 0), NULLIF(h.http_d_auto_m, 0), CAST(ROUND(LEAST({max_stored_tt_sec}, GREATEST(1, CASE WHEN COALESCE(p.macro_tt_auto_s, 0) > 0 THEN p.macro_tt_auto_s WHEN COALESCE(h.http_auto_s, 0) > 0 THEN h.http_auto_s ELSE {probe_fallback_tt_sec} END)) * {offset_auto_mps}) AS INTEGER)))::INTEGER AS d_auto_m
    FROM tmp_infra_probe_plan p LEFT JOIN tmp_infra_probe_http_res h ON p.parent_res9 = h.parent_res9 AND p.hub_res11 = h.hub_res11 LEFT JOIN stop_access s ON p.parent_res9 = s.parent_res9
), rep_tc AS (
    SELECT block_res8, hub_res11, tt_auto_hub_s, d_auto_m,
        LEAST({max_stored_tt_sec}, GREATEST(1, LEAST(CASE WHEN hub_res11 = 0 THEN {probe_fallback_tt_sec} WHEN hub_in_iso_tc60 AND COALESCE(http_tc_s, 0) BETWEEN 1 AND {max_stored_tt_sec} THEN http_tc_s ELSE CAST(ROUND(LEAST(COALESCE(walk_tram_s, {transit_fallback_walk_sec}) + {transit_wait_penalty_sec} + GREATEST(1000.0, d_auto_m::DOUBLE) / {transit_tram_rail_speed_mps}, COALESCE(walk_bus_s, {transit_fallback_walk_sec}) + {transit_wait_penalty_sec} + GREATEST(1000.0, d_auto_m::DOUBLE) / {transit_bus_speed_mps})) AS INTEGER) END, CAST(tt_auto_hub_s AS INTEGER) * 50)))::SMALLINT AS tt_transit_hub_s
    FROM rep_base
), rep_scored AS (
    SELECT block_res8, hub_res11, tt_transit_hub_s, tt_auto_hub_s, ROUND(tt_transit_hub_s::DOUBLE / GREATEST(1.0, tt_auto_hub_s::DOUBLE), 2)::DOUBLE AS tc_vs_car_ratio, d_auto_m FROM rep_tc
)
SELECT pp.parent_res9::BIGINT AS parent_res9, rs.hub_res11::BIGINT AS hub_res11, rs.tt_transit_hub_s::SMALLINT AS tt_transit_hub_s, rs.tt_auto_hub_s::SMALLINT AS tt_auto_hub_s, rs.tc_vs_car_ratio::DOUBLE AS tc_vs_car_ratio, rs.d_auto_m::INTEGER AS d_auto_m
FROM tmp_infra_probe_parents pp JOIN rep_scored rs ON pp.block_res8 = rs.block_res8 ORDER BY pp.parent_res9 ASC, rs.hub_res11 ASC;
