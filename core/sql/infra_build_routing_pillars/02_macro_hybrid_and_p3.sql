-- core/sql/infra_build_routing_pillars/02_macro_hybrid_and_p3.sql
-- [REG-VAL-07], [REG-VAL-08], [REG-VAL-09], [REG-VAL-11], [GLOBAL-ARC-45], [GLOBAL-ARC-49], [GLOBAL-ARC-50] & [GLOBAL-ARC-51]
-- INFRA Stage 50 Pass 3: H3 Res 9 auto-routable parents & hybrid macro pairing (5 rare 15->30->45 km + dense k=4/8 + P3).
CREATE TEMP TABLE IF NOT EXISTS tmp_infra_wave_origins (origin_res11 BIGINT, h3_res9 BIGINT, block_res8 BIGINT, h3_res6 BIGINT, road_class VARCHAR, flow_direction VARCHAR, is_true_intersection BOOLEAN, n_child_res12 SMALLINT, x_3812 DOUBLE, y_3812 DOUBLE, lon DOUBLE, lat DOUBLE);
CREATE TEMP TABLE IF NOT EXISTS tmp_infra_halo_r6 (h3_res6 BIGINT);
CREATE TEMP TABLE IF NOT EXISTS tmp_infra_macro_iso_reach (block_res8 BIGINT, target_res9 BIGINT, mode VARCHAR, iso_contour_min SMALLINT);
CREATE TEMP TABLE IF NOT EXISTS tmp_infra_macro_radii (tier_idx INTEGER, radius_m DOUBLE);
CREATE OR REPLACE TEMP TABLE tmp_infra_macro_all_targets AS
WITH raw_u AS (
    SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, target_res11::BIGINT AS target_res11, x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat FROM {targets_0d_expr}
    UNION ALL SELECT entity_id::VARCHAR, tuple_slug::VARCHAR, target_res11::BIGINT, x_3812::DOUBLE, y_3812::DOUBLE, lon::DOUBLE, lat::DOUBLE FROM {out_targets_0d_table}
    UNION ALL SELECT entity_id::VARCHAR, tuple_slug::VARCHAR, target_res11::BIGINT, x_3812::DOUBLE, y_3812::DOUBLE, lon::DOUBLE, lat::DOUBLE FROM {targets_1d_expr}
    UNION ALL SELECT entity_id::VARCHAR, tuple_slug::VARCHAR, anchor_res11::BIGINT, x_3812::DOUBLE, y_3812::DOUBLE, lon::DOUBLE, lat::DOUBLE FROM {targets_2d_s1_expr}
    UNION ALL SELECT entity_id::VARCHAR, tuple_slug::VARCHAR, anchor_res11::BIGINT, x_3812::DOUBLE, y_3812::DOUBLE, lon::DOUBLE, lat::DOUBLE FROM {targets_2d_sn_expr}
    UNION ALL SELECT pole_id::VARCHAR, pole_stratum_slug::VARCHAR, target_res11::BIGINT, x_3812::DOUBLE, y_3812::DOUBLE, lon::DOUBLE, lat::DOUBLE FROM {elected_poles_expr}
    UNION ALL SELECT pole_id::VARCHAR, pole_stratum_slug::VARCHAR, target_res11::BIGINT, x_3812::DOUBLE, y_3812::DOUBLE, lon::DOUBLE, lat::DOUBLE FROM {out_elected_poles_table}
)
SELECT u.entity_id, TRIM(cfg.quota_group_slug)::VARCHAR AS quota_group_slug, u.target_res11, h3_to_parent_macro(u.target_res11, 9)::BIGINT AS target_res9, h3_to_parent_macro(u.target_res11, 6)::BIGINT AS h3_res6,
    (TRIM(cfg.quota_group_slug) IN ('highway_primary_road', 'highway_secondary_road'))::BOOLEAN AS is_dense_grp,
    FIRST(u.x_3812 ORDER BY u.entity_id ASC)::DOUBLE AS x_3812, FIRST(u.y_3812 ORDER BY u.entity_id ASC)::DOUBLE AS y_3812, FIRST(u.lon ORDER BY u.entity_id ASC)::DOUBLE AS lon, FIRST(u.lat ORDER BY u.entity_id ASC)::DOUBLE AS lat,
    MAX(CAST(TRIM(cfg.knn_quota) AS INTEGER))::INTEGER AS knn_quota, MAX(CAST(TRIM(cfg.knn_safety_margin) AS INTEGER))::INTEGER AS knn_safety_margin,
    BOOL_OR(CAST(SPLIT_PART(TRIM(cfg.walk_s_m), ':', 1) AS INTEGER) > 0 OR CAST(SPLIT_PART(TRIM(cfg.tc_s_m), ':', 1) AS INTEGER) > 0)::BOOLEAN AS elig_walk,
    BOOL_OR(CAST(SPLIT_PART(TRIM(cfg.bike_s_m), ':', 1) AS INTEGER) > 0)::BOOLEAN AS elig_bike, BOOL_OR(CAST(SPLIT_PART(TRIM(cfg.auto_s_m), ':', 1) AS INTEGER) > 0)::BOOLEAN AS elig_auto
FROM raw_u u JOIN tmp_cfg_routing_tuples_36 cfg ON u.tuple_slug = TRIM(cfg.tuple_slug)
WHERE LOWER(TRIM(cfg.enabled)) = 'true' AND LOWER(TRIM(cfg.is_macro_regional_target)) = 'true' AND TRIM(cfg.routing_stratum) IN ('STRATUM_0_DISCRETE_POLE', 'STRATUM_3_CATCHMENT_R9') AND CAST(TRIM(cfg.knn_quota) AS INTEGER) > 0 AND u.target_res11 > 0
GROUP BY 1, 2, 3, 4, 5, 6;
-- [MACRO_WAVE_START]
CREATE OR REPLACE TEMP TABLE tmp_infra_macro_parents AS
WITH ranked_r9 AS (
    SELECT COALESCE(NULLIF(o.h3_res9, 0), h3_to_parent_macro(o.origin_res11, 9))::BIGINT AS parent_res9, COALESCE(NULLIF(o.block_res8, 0), h3_to_parent_macro(o.origin_res11, 8))::BIGINT AS block_res8,
        o.origin_res11::BIGINT AS origin_res11, o.x_3812::DOUBLE AS x_3812, o.y_3812::DOUBLE AS y_3812, o.lon::DOUBLE AS lon, o.lat::DOUBLE AS lat,
        row_number() OVER (PARTITION BY COALESCE(NULLIF(o.h3_res9, 0), h3_to_parent_macro(o.origin_res11, 9)) ORDER BY CASE
                WHEN UPPER(COALESCE(o.flow_direction, 'TWOWAY')) != 'PEDESTRIAN_ONLY' AND LOWER(TRIM(rm.is_habitable_magnet)) = 'true' AND CAST(TRIM(rm.class_prio) AS INTEGER) BETWEEN 1 AND 4 THEN 0
                WHEN UPPER(COALESCE(o.flow_direction, 'TWOWAY')) != 'PEDESTRIAN_ONLY' AND LOWER(TRIM(rm.is_habitable_magnet)) = 'true' AND CAST(TRIM(rm.class_prio) AS INTEGER) = 5 THEN 1
                WHEN UPPER(COALESCE(o.flow_direction, 'TWOWAY')) != 'PEDESTRIAN_ONLY' AND rm.road_class IS NOT NULL AND CAST(TRIM(rm.default_speed_kmh) AS INTEGER) >= 15 THEN 2 ELSE 3 END ASC,
            CASE WHEN UPPER(COALESCE(o.flow_direction, 'TWOWAY')) = 'TWOWAY' THEN 0 WHEN UPPER(COALESCE(o.flow_direction, '')) IN ('ONEWAY_FWD', 'ONEWAY_REV') THEN 1 ELSE 2 END ASC,
            CASE WHEN o.is_true_intersection THEN 0 ELSE 1 END ASC, COALESCE(o.n_child_res12, 1) DESC, o.origin_res11 ASC) AS rk
    FROM tmp_infra_wave_origins o LEFT JOIN tmp_cfg_road_magnets_36 rm ON LOWER(COALESCE(o.road_class, '')) = LOWER(TRIM(rm.road_class)) WHERE o.origin_res11 > 0
)
SELECT parent_res9, block_res8, origin_res11, x_3812, y_3812, lon, lat FROM ranked_r9 WHERE rk = 1 ORDER BY parent_res9 ASC;
CREATE OR REPLACE TEMP TABLE tmp_infra_macro_srcs_flat AS SELECT block_res8, parent_res9, origin_res11, lon, lat FROM tmp_infra_macro_parents ORDER BY block_res8 ASC, parent_res9 ASC;
CREATE OR REPLACE TEMP TABLE tmp_infra_macro_tgts_flat AS
WITH rad AS (SELECT COALESCE(MAX(radius_m) FILTER (WHERE tier_idx = 1), 15000.0) AS r1, COALESCE(MAX(radius_m) FILTER (WHERE tier_idx = 2), 30000.0) AS r2, COALESCE(MAX(radius_m) FILTER (WHERE tier_idx = 3), 45000.0) AS r3, GREATEST(COALESCE(MAX(radius_m), 45000.0), 15000.0) AS r_max, 1 AS _k FROM tmp_infra_macro_radii),
blk_c AS (SELECT block_res8, AVG(x_3812) AS bx, AVG(y_3812) AS by, 1 AS _k FROM tmp_infra_macro_parents GROUP BY 1),
wave_bbox AS (SELECT MIN(b.bx) AS min_x, MAX(b.bx) AS max_x, MIN(b.by) AS min_y, MAX(b.by) AS max_y, 1 AS _k FROM blk_c b),
rare_grps AS (SELECT quota_group_slug, MAX(knn_quota) AS knn_quota, 1 AS _k FROM tmp_infra_macro_all_targets WHERE NOT is_dense_grp GROUP BY 1),
rare_g AS MATERIALIZED (
    SELECT e.*, CAST(FLOOR(e.x_3812 / rd.r1) AS INTEGER) AS gx1, CAST(FLOOR(e.y_3812 / rd.r1) AS INTEGER) AS gy1, CAST(FLOOR(e.x_3812 / rd.r2) AS INTEGER) AS gx2, CAST(FLOOR(e.y_3812 / rd.r2) AS INTEGER) AS gy2, CAST(FLOOR(e.x_3812 / rd.r3) AS INTEGER) AS gx3, CAST(FLOOR(e.y_3812 / rd.r3) AS INTEGER) AS gy3, rd.r1, rd.r2, rd.r3
    FROM tmp_infra_macro_all_targets e JOIN rad rd ON rd._k = 1 JOIN wave_bbox wb ON wb._k = 1
    WHERE NOT e.is_dense_grp AND e.x_3812 BETWEEN wb.min_x - rd.r_max AND wb.max_x + rd.r_max AND e.y_3812 BETWEEN wb.min_y - rd.r_max AND wb.max_y + rd.r_max
), t1_rare AS (
    SELECT bc.block_res8, e.quota_group_slug, e.entity_id, e.target_res11, e.target_res9, e.lon, e.lat, e.knn_quota, e.knn_safety_margin, e.elig_walk, e.elig_bike, e.elig_auto, (e.x_3812 - bc.bx)*(e.x_3812 - bc.bx) + (e.y_3812 - bc.by)*(e.y_3812 - bc.by) AS d2
    FROM (SELECT b.block_res8, b.bx, b.by, CAST(FLOOR(b.bx / rd.r1) AS INTEGER) + dx.dx AS gx1, CAST(FLOOR(b.by / rd.r1) AS INTEGER) + dy.dy AS gy1 FROM blk_c b JOIN rad rd ON b._k = rd._k CROSS JOIN (VALUES (-1),(0),(1)) dx(dx) CROSS JOIN (VALUES (-1),(0),(1)) dy(dy)) bc
    JOIN rare_g e ON e.gx1 = bc.gx1 AND e.gy1 = bc.gy1 WHERE ((e.x_3812 - bc.bx)*(e.x_3812 - bc.bx) + (e.y_3812 - bc.by)*(e.y_3812 - bc.by)) <= e.r1 * e.r1
), need_t2 AS (
    SELECT bc.block_res8, bc.bx, bc.by, rg.quota_group_slug, rg.knn_quota, CAST(FLOOR(bc.bx / rd.r2) AS INTEGER) + dx.dx AS gx2, CAST(FLOOR(bc.by / rd.r2) AS INTEGER) + dy.dy AS gy2
    FROM blk_c bc JOIN rare_grps rg ON bc._k = rg._k JOIN rad rd ON bc._k = rd._k LEFT JOIN (SELECT block_res8, quota_group_slug, COUNT(DISTINCT entity_id) AS cnt FROM t1_rare GROUP BY 1, 2) c1 ON bc.block_res8 = c1.block_res8 AND rg.quota_group_slug = c1.quota_group_slug
    CROSS JOIN (VALUES (-1),(0),(1)) dx(dx) CROSS JOIN (VALUES (-1),(0),(1)) dy(dy) WHERE COALESCE(c1.cnt, 0) < rg.knn_quota
), t2_rare AS (
    SELECT n.block_res8, e.quota_group_slug, e.entity_id, e.target_res11, e.target_res9, e.lon, e.lat, e.knn_quota, e.knn_safety_margin, e.elig_walk, e.elig_bike, e.elig_auto, (e.x_3812 - n.bx)*(e.x_3812 - n.bx) + (e.y_3812 - n.by)*(e.y_3812 - n.by) AS d2
    FROM need_t2 n JOIN rare_g e ON e.quota_group_slug = n.quota_group_slug AND e.gx2 = n.gx2 AND e.gy2 = n.gy2 WHERE ((e.x_3812 - n.bx)*(e.x_3812 - n.bx) + (e.y_3812 - n.by)*(e.y_3812 - n.by)) <= e.r2 * e.r2
), t12_rare AS (SELECT * FROM t1_rare UNION ALL SELECT * FROM t2_rare),
need_t3 AS (
    SELECT bc.block_res8, bc.bx, bc.by, rg.quota_group_slug, rg.knn_quota, CAST(FLOOR(bc.bx / rd.r3) AS INTEGER) + dx.dx AS gx3, CAST(FLOOR(bc.by / rd.r3) AS INTEGER) + dy.dy AS gy3
    FROM blk_c bc JOIN rare_grps rg ON bc._k = rg._k JOIN rad rd ON bc._k = rd._k LEFT JOIN (SELECT block_res8, quota_group_slug, COUNT(DISTINCT entity_id) AS cnt FROM t12_rare GROUP BY 1, 2) c2 ON bc.block_res8 = c2.block_res8 AND rg.quota_group_slug = c2.quota_group_slug
    CROSS JOIN (VALUES (-1),(0),(1)) dx(dx) CROSS JOIN (VALUES (-1),(0),(1)) dy(dy) WHERE COALESCE(c2.cnt, 0) < rg.knn_quota
), t3_rare AS (
    SELECT n.block_res8, e.quota_group_slug, e.entity_id, e.target_res11, e.target_res9, e.lon, e.lat, e.knn_quota, e.knn_safety_margin, e.elig_walk, e.elig_bike, e.elig_auto, (e.x_3812 - n.bx)*(e.x_3812 - n.bx) + (e.y_3812 - n.by)*(e.y_3812 - n.by) AS d2
    FROM need_t3 n JOIN rare_g e ON e.quota_group_slug = n.quota_group_slug AND e.gx3 = n.gx3 AND e.gy3 = n.gy3 WHERE ((e.x_3812 - n.bx)*(e.x_3812 - n.bx) + (e.y_3812 - n.by)*(e.y_3812 - n.by)) <= e.r3 * e.r3
), dense_c AS (
    SELECT bc.block_res8, e.quota_group_slug, e.entity_id, e.target_res11, e.target_res9, e.lon, e.lat, e.knn_quota, e.knn_safety_margin, e.elig_walk, e.elig_bike, e.elig_auto, (e.x_3812 - bc.bx)*(e.x_3812 - bc.bx) + (e.y_3812 - bc.by)*(e.y_3812 - bc.by) AS d2
    FROM (SELECT b.block_res8, b.bx, b.by, CAST(FLOOR(b.bx / rd.r2) AS INTEGER) + dx.dx AS gx, CAST(FLOOR(b.by / rd.r2) AS INTEGER) + dy.dy AS gy FROM blk_c b JOIN rad rd ON b._k = rd._k CROSS JOIN (VALUES (-1),(0),(1)) dx(dx) CROSS JOIN (VALUES (-1),(0),(1)) dy(dy)) bc
    JOIN (SELECT t.*, CAST(FLOOR(t.x_3812 / rd.r2) AS INTEGER) AS gx, CAST(FLOOR(t.y_3812 / rd.r2) AS INTEGER) AS gy FROM tmp_infra_macro_all_targets t JOIN tmp_infra_halo_r6 h ON t.h3_res6 = h.h3_res6 JOIN rad rd ON rd._k = 1 WHERE t.is_dense_grp) e ON e.gx = bc.gx AND e.gy = bc.gy
), all_cands AS (
    SELECT * FROM (SELECT * FROM t12_rare UNION ALL SELECT * FROM t3_rare UNION ALL SELECT * FROM dense_c QUALIFY row_number() OVER (PARTITION BY block_res8, quota_group_slug, entity_id ORDER BY d2 ASC, target_res11 ASC) = 1)
    QUALIFY row_number() OVER (PARTITION BY block_res8, quota_group_slug, target_res11 ORDER BY d2 ASC, entity_id ASC) = 1
), mode_iso_flag AS (SELECT mode, TRUE AS has_iso FROM tmp_infra_macro_iso_reach GROUP BY 1),
by_mode AS (
    SELECT block_res8, quota_group_slug, entity_id, target_res11, target_res9, lon, lat, knn_quota, knn_safety_margin, d2, 'pedestrian'::VARCHAR AS mode FROM all_cands WHERE elig_walk AND d2 <= {max_walk_d2}
    UNION ALL SELECT block_res8, quota_group_slug, entity_id, target_res11, target_res9, lon, lat, knn_quota, knn_safety_margin, d2, 'bicycle'::VARCHAR FROM all_cands WHERE elig_bike AND d2 <= {max_bike_d2}
    UNION ALL SELECT block_res8, quota_group_slug, entity_id, target_res11, target_res9, lon, lat, knn_quota, knn_safety_margin, d2, 'auto'::VARCHAR FROM all_cands WHERE elig_auto
), p3_rk AS (
    SELECT m.*, (ir.iso_contour_min IS NOT NULL)::BOOLEAN AS iso_hit, COALESCE(mf.has_iso, FALSE)::BOOLEAN AS mode_has_iso,
        row_number() OVER (PARTITION BY m.block_res8, m.quota_group_slug, m.mode ORDER BY (ir.iso_contour_min IS NOT NULL) DESC, COALESCE(ir.iso_contour_min, 32767::SMALLINT) ASC, m.d2 ASC, m.target_res11 ASC)::INTEGER AS rk_topo
    FROM by_mode m LEFT JOIN tmp_infra_macro_iso_reach ir ON m.block_res8 = ir.block_res8 AND m.target_res9 = ir.target_res9 AND m.mode = ir.mode LEFT JOIN mode_iso_flag mf ON m.mode = mf.mode
), kept AS (SELECT *, BOOL_OR(iso_hit AND rk_topo <= knn_quota) OVER (PARTITION BY block_res8, quota_group_slug, mode) AS has_iso_core FROM p3_rk)
SELECT block_res8::BIGINT AS block_res8, target_res11::BIGINT AS target_res11, FIRST(lon ORDER BY d2 ASC, target_res11 ASC, entity_id ASC)::DOUBLE AS lon, FIRST(lat ORDER BY d2 ASC, target_res11 ASC, entity_id ASC)::DOUBLE AS lat,
    BOOL_OR(mode = 'pedestrian')::BOOLEAN AS elig_walk, BOOL_OR(mode = 'bicycle')::BOOLEAN AS elig_bike, BOOL_OR(mode = 'auto')::BOOLEAN AS elig_auto
FROM kept WHERE (mode = 'auto' AND (rk_topo <= knn_quota OR (rk_topo <= knn_quota + LEAST(knn_safety_margin, CASE WHEN has_iso_core THEN 1 ELSE {valhalla_fetch_margin_cap} END) AND (iso_hit OR NOT mode_has_iso))))
   OR (mode IN ('pedestrian', 'bicycle') AND rk_topo <= knn_quota + knn_safety_margin AND (iso_hit OR NOT mode_has_iso))
GROUP BY 1, 2 ORDER BY block_res8 ASC, MIN(d2) ASC, target_res11 ASC;
