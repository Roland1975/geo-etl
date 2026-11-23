-- core/sql/probe_regional_macro_routes/01_macro_parents_and_targets.sql
-- [REG-VAL-05], [REG-VAL-06], [REG-VAL-07], [REG-VAL-08], [REG-VAL-09], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-51] H3 Res 9 parent representative anchors and K-NN regional macro targets.

CREATE OR REPLACE TEMP TABLE tmp_macro_sampled_parents AS
WITH ranked_r9 AS (
    SELECT COALESCE(NULLIF(o.h3_res9, 0), h3_to_parent_macro(o.origin_res11, 9))::BIGINT AS parent_res9,
        COALESCE(NULLIF(o.h3_res8, 0), h3_to_parent_macro(o.origin_res11, 8))::BIGINT AS block_res8,
        o.origin_res11::BIGINT AS origin_res11, o.x_3812::DOUBLE AS x_3812, o.y_3812::DOUBLE AS y_3812, o.lon::DOUBLE AS lon, o.lat::DOUBLE AS lat,
        (UPPER(COALESCE(o.flow_direction, 'TWOWAY')) != 'PEDESTRIAN_ONLY'
            AND rm.road_class IS NOT NULL
            AND CAST(TRIM(rm.default_speed_kmh) AS INTEGER) >= 15)::BOOLEAN AS is_auto_routable,
        row_number() OVER (
            PARTITION BY COALESCE(NULLIF(o.h3_res9, 0), h3_to_parent_macro(o.origin_res11, 9))
            ORDER BY
                CASE
                    WHEN UPPER(COALESCE(o.flow_direction, 'TWOWAY')) != 'PEDESTRIAN_ONLY'
                        AND LOWER(TRIM(rm.is_habitable_magnet)) = 'true'
                        AND CAST(TRIM(rm.class_prio) AS INTEGER) BETWEEN 1 AND 4 THEN 0
                    WHEN UPPER(COALESCE(o.flow_direction, 'TWOWAY')) != 'PEDESTRIAN_ONLY'
                        AND LOWER(TRIM(rm.is_habitable_magnet)) = 'true'
                        AND CAST(TRIM(rm.class_prio) AS INTEGER) = 5 THEN 1
                    WHEN UPPER(COALESCE(o.flow_direction, 'TWOWAY')) != 'PEDESTRIAN_ONLY'
                        AND rm.road_class IS NOT NULL
                        AND CAST(TRIM(rm.default_speed_kmh) AS INTEGER) >= 15 THEN 2
                    ELSE 3
                END ASC,
                CASE WHEN UPPER(COALESCE(o.flow_direction, 'TWOWAY')) = 'TWOWAY' THEN 0 WHEN UPPER(COALESCE(o.flow_direction, '')) IN ('ONEWAY_FWD', 'ONEWAY_REV') THEN 1 ELSE 2 END ASC,
                CASE WHEN o.is_true_intersection THEN 0 ELSE 1 END ASC,
                COALESCE(o.n_child_res12, 1) DESC,
                o.origin_res11 ASC
        ) AS rk
    FROM {origins_res11_expr} o
    LEFT JOIN tmp_cfg_road_magnets_36 rm ON LOWER(COALESCE(o.road_class, '')) = LOWER(TRIM(rm.road_class))
    WHERE o.origin_res11 IS NOT NULL AND o.origin_res11 > 0
)
SELECT parent_res9, block_res8, origin_res11, x_3812, y_3812, lon, lat, is_auto_routable FROM ranked_r9 WHERE rk = 1 ORDER BY parent_res9 ASC;

CREATE OR REPLACE TEMP TABLE tmp_macro_entity_targets AS
WITH raw_union AS (
    SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, target_res11::BIGINT AS target_res11, x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat FROM {targets_0d_expr}
    UNION ALL SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, target_res11::BIGINT AS target_res11, x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat FROM {targets_1d_expr}
    UNION ALL SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, anchor_res11::BIGINT AS target_res11, x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat FROM {targets_2d_s1_expr}
    UNION ALL SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, anchor_res11::BIGINT AS target_res11, x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat FROM {targets_2d_sn_expr}
),
classified AS (
    SELECT u.entity_id, u.tuple_slug, TRIM(cfg.quota_group_slug)::VARCHAR AS quota_group_slug,
        CASE WHEN LOWER(TRIM(cfg.is_macro_regional_target)) = 'true'
             THEN REPLACE(REPLACE(TRIM(cfg.quota_group_slug), 'highway_motorway_axis', 'motorway_onramp'), 'highway_', '') ELSE NULL END::VARCHAR AS macro_cat,
        u.target_res11, u.x_3812, u.y_3812, u.lon, u.lat,
        CAST(TRIM(cfg.knn_quota) AS INTEGER) AS knn_quota, CAST(TRIM(cfg.knn_safety_margin) AS INTEGER) AS knn_safety_margin,
        (CAST(SPLIT_PART(TRIM(cfg.walk_s_m), ':', 1) AS INTEGER) > 0 OR CAST(SPLIT_PART(TRIM(cfg.tc_s_m), ':', 1) AS INTEGER) > 0)::BOOLEAN AS elig_walk,
        (CAST(SPLIT_PART(TRIM(cfg.bike_s_m), ':', 1) AS INTEGER) > 0)::BOOLEAN AS elig_bike,
        (CAST(SPLIT_PART(TRIM(cfg.auto_s_m), ':', 1) AS INTEGER) > 0)::BOOLEAN AS elig_auto
    FROM raw_union u JOIN tmp_cfg_routing_tuples_36 cfg ON u.tuple_slug = TRIM(cfg.tuple_slug)
    WHERE LOWER(TRIM(cfg.enabled)) = 'true' AND TRIM(cfg.routing_stratum) IN ('STRATUM_0_DISCRETE_POLE', 'STRATUM_3_CATCHMENT_R9')
      AND CAST(TRIM(cfg.knn_quota) AS INTEGER) > 0 AND u.target_res11 IS NOT NULL AND u.target_res11 > 0
)
SELECT entity_id, tuple_slug, quota_group_slug, macro_cat, target_res11,
    FIRST(x_3812 ORDER BY entity_id ASC) AS x_3812, FIRST(y_3812 ORDER BY entity_id ASC) AS y_3812, FIRST(lon ORDER BY entity_id ASC) AS lon, FIRST(lat ORDER BY entity_id ASC) AS lat, MAX(knn_quota) AS knn_quota, MAX(knn_safety_margin) AS knn_safety_margin,
    BOOL_OR(elig_walk) AS elig_walk, BOOL_OR(elig_bike) AS elig_bike, BOOL_OR(elig_auto) AS elig_auto
FROM classified WHERE macro_cat IS NOT NULL GROUP BY 1, 2, 3, 4, 5;

CREATE OR REPLACE TEMP TABLE tmp_macro_unique_targets AS
SELECT target_res11, FIRST(macro_cat ORDER BY macro_cat ASC) AS macro_cat, FIRST(tuple_slug ORDER BY tuple_slug ASC) AS tuple_slug,
    FIRST(x_3812 ORDER BY entity_id ASC) AS x_3812, FIRST(y_3812 ORDER BY entity_id ASC) AS y_3812, FIRST(lon ORDER BY entity_id ASC) AS lon, FIRST(lat ORDER BY entity_id ASC) AS lat, MAX(knn_quota) AS knn_quota,
    BOOL_OR(elig_walk) AS elig_walk, BOOL_OR(elig_bike) AS elig_bike, BOOL_OR(elig_auto) AS elig_auto
FROM tmp_macro_entity_targets GROUP BY 1;

CREATE OR REPLACE TEMP TABLE tmp_macro_srcs_flat AS
SELECT block_res8, parent_res9, origin_res11, lon, lat FROM tmp_macro_sampled_parents ORDER BY block_res8 ASC, parent_res9 ASC;

CREATE OR REPLACE TEMP TABLE tmp_macro_tgts_flat AS
WITH blk_c AS (
    SELECT block_res8, AVG(x_3812) AS bx, AVG(y_3812) AS by, CAST(FLOOR(AVG(x_3812) / 15000.0) AS INTEGER) AS gx, CAST(FLOOR(AVG(y_3812) / 15000.0) AS INTEGER) AS gy
    FROM tmp_macro_sampled_parents GROUP BY 1
),
blk_grid AS (SELECT bc.block_res8, bc.bx, bc.by, bc.gx + dx.x AS gx, bc.gy + dy.y AS gy FROM blk_c bc, (VALUES (-1), (0), (1)) dx(x), (VALUES (-1), (0), (1)) dy(y)),
grp_cnt AS (SELECT quota_group_slug, COUNT(*) AS n_rows FROM tmp_macro_entity_targets GROUP BY 1),
e_prep AS (SELECT e.*, (g.n_rows > 2000) AS is_dense_grp, CAST(FLOOR(e.x_3812 / 15000.0) AS INTEGER) AS gx, CAST(FLOOR(e.y_3812 / 15000.0) AS INTEGER) AS gy FROM tmp_macro_entity_targets e JOIN grp_cnt g USING (quota_group_slug)),
raw_cands AS (
    SELECT bc.block_res8, e.quota_group_slug, e.tuple_slug, e.entity_id, e.target_res11, e.lon, e.lat, e.knn_quota, e.knn_safety_margin, e.elig_walk, e.elig_bike, e.elig_auto,
        (e.x_3812 - bc.bx)*(e.x_3812 - bc.bx) + (e.y_3812 - bc.by)*(e.y_3812 - bc.by) AS d2
    FROM blk_grid bc JOIN e_prep e ON e.is_dense_grp AND e.gx = bc.gx AND e.gy = bc.gy
    UNION ALL
    SELECT bc.block_res8, e.quota_group_slug, e.tuple_slug, e.entity_id, e.target_res11, e.lon, e.lat, e.knn_quota, e.knn_safety_margin, e.elig_walk, e.elig_bike, e.elig_auto,
        (e.x_3812 - bc.bx)*(e.x_3812 - bc.bx) + (e.y_3812 - bc.by)*(e.y_3812 - bc.by) AS d2
    FROM blk_c bc JOIN e_prep e ON NOT e.is_dense_grp
),
best_ent_anchor AS (SELECT * FROM raw_cands QUALIFY row_number() OVER (PARTITION BY block_res8, quota_group_slug, entity_id ORDER BY d2 ASC, target_res11 ASC) = 1),
dedup_grp_anchor AS (SELECT * FROM best_ent_anchor QUALIFY row_number() OVER (PARTITION BY block_res8, quota_group_slug, target_res11 ORDER BY d2 ASC, entity_id ASC) = 1),
knn_per_blk AS (SELECT * FROM dedup_grp_anchor QUALIFY row_number() OVER (PARTITION BY block_res8, quota_group_slug ORDER BY d2 ASC, target_res11 ASC) <= knn_quota + knn_safety_margin)
SELECT block_res8::BIGINT AS block_res8, target_res11::BIGINT AS target_res11, FIRST(lon ORDER BY d2 ASC, target_res11 ASC, entity_id ASC)::DOUBLE AS lon, FIRST(lat ORDER BY d2 ASC, target_res11 ASC, entity_id ASC)::DOUBLE AS lat,
    BOOL_OR(elig_walk AND d2 <= {max_walk_d2})::BOOLEAN AS elig_walk, BOOL_OR(elig_bike AND d2 <= {max_bike_d2})::BOOLEAN AS elig_bike, BOOL_OR(elig_auto)::BOOLEAN AS elig_auto
FROM knn_per_blk GROUP BY 1, 2
HAVING BOOL_OR(elig_walk AND d2 <= {max_walk_d2}) OR BOOL_OR(elig_bike AND d2 <= {max_bike_d2}) OR BOOL_OR(elig_auto)
ORDER BY block_res8 ASC, MIN(d2) ASC, target_res11 ASC;
