-- core/sql/probe_regional_macro_routes/01_macro_parents_and_targets.sql
-- VERSION ID: 04
-- [REG-VAL-05], [REG-VAL-06], [REG-VAL-07], [REG-VAL-08], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] H3 Res 9 parent representative anchors and K-NN regional macro targets.

CREATE OR REPLACE TEMP TABLE tmp_macro_sampled_parents AS
WITH ranked_r9 AS (
    SELECT
        COALESCE(NULLIF(o.h3_res9, 0), h3_to_parent_macro(o.origin_res11, 9))::BIGINT AS parent_res9,
        COALESCE(NULLIF(o.h3_res8, 0), h3_to_parent_macro(o.origin_res11, 8))::BIGINT AS block_res8,
        o.origin_res11::BIGINT AS origin_res11,
        o.x_3812::DOUBLE AS x_3812,
        o.y_3812::DOUBLE AS y_3812,
        o.lon::DOUBLE AS lon,
        o.lat::DOUBLE AS lat,
        row_number() OVER (
            PARTITION BY COALESCE(NULLIF(o.h3_res9, 0), h3_to_parent_macro(o.origin_res11, 9))
            ORDER BY CASE WHEN o.is_true_intersection THEN 0 ELSE 1 END ASC,
                     CASE WHEN o.flow_direction = 'TWOWAY' THEN 0 ELSE 1 END ASC,
                     COALESCE(o.n_child_res12, 1) DESC,
                     o.origin_res11 ASC
        ) AS rk
    FROM {origins_res11_expr} o
    WHERE o.origin_res11 IS NOT NULL AND o.origin_res11 > 0
)
SELECT parent_res9, block_res8, origin_res11, x_3812, y_3812, lon, lat
FROM ranked_r9
WHERE rk = 1
ORDER BY parent_res9 ASC;

CREATE OR REPLACE TEMP TABLE tmp_macro_entity_targets AS
WITH raw_union AS (
    SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, target_res11::BIGINT AS target_res11,
        x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat
    FROM {targets_0d_expr}
    UNION ALL
    SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, target_res11::BIGINT AS target_res11,
        x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat
    FROM {targets_1d_expr}
    UNION ALL
    SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, anchor_res11::BIGINT AS target_res11,
        x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat
    FROM {targets_2d_s1_expr}
    UNION ALL
    SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, anchor_res11::BIGINT AS target_res11,
        x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat
    FROM {targets_2d_sn_expr}
),
classified AS (
    SELECT
        u.entity_id,
        u.tuple_slug,
        CASE
            WHEN (starts_with(u.tuple_slug, 'stop_') AND ends_with(u.tuple_slug, '__stop_rail')) OR u.tuple_slug = 'lu_transportation__railway' THEN 'sncb_rail'
            WHEN u.tuple_slug IN ('poi_hospital__hospital', 'lu_medical__hospital', 'bld_medical__hospital') THEN 'hospital'
            WHEN u.tuple_slug IN ('poi_government_office__town_hall', 'poi_government_office__government_office') THEN 'town_hall'
            WHEN u.tuple_slug IN ('highway_motorway_onramp', 'highway_motorway_axis') THEN 'motorway_onramp'
            WHEN u.tuple_slug = 'highway_primary_road' THEN 'primary_road'
            WHEN u.tuple_slug = 'highway_secondary_road' THEN 'secondary_road'
            ELSE NULL
        END::VARCHAR AS macro_cat,
        u.target_res11,
        u.x_3812,
        u.y_3812,
        u.lon,
        u.lat,
        COALESCE(TRY_CAST(TRIM(cfg.knn_quota) AS INTEGER), 0) AS knn_quota,
        COALESCE(TRY_CAST(TRIM(cfg.knn_safety_margin) AS INTEGER), 0) AS knn_safety_margin,
        (COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.walk_s_m), ':', 1) AS INTEGER), 0) > 0
         OR COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.tc_s_m), ':', 1) AS INTEGER), 0) > 0)::BOOLEAN AS elig_walk,
        (COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.bike_s_m), ':', 1) AS INTEGER), 0) > 0)::BOOLEAN AS elig_bike,
        (COALESCE(TRY_CAST(SPLIT_PART(TRIM(cfg.auto_s_m), ':', 1) AS INTEGER), 0) > 0)::BOOLEAN AS elig_auto
    FROM raw_union u
    JOIN tmp_cfg_routing_tuples_36 cfg ON u.tuple_slug = TRIM(cfg.tuple_slug)
    WHERE LOWER(TRIM(cfg.enabled)) = 'true' AND TRIM(cfg.routing_stratum) != 'STRATUM_0_NON_ROUTED' AND COALESCE(TRY_CAST(TRIM(cfg.knn_quota) AS INTEGER), 0) > 0 AND u.target_res11 IS NOT NULL AND u.target_res11 > 0
)
SELECT
    entity_id, tuple_slug, macro_cat, target_res11,
    FIRST(x_3812) AS x_3812, FIRST(y_3812) AS y_3812, FIRST(lon) AS lon, FIRST(lat) AS lat,
    MAX(knn_quota) AS knn_quota, MAX(knn_safety_margin) AS knn_safety_margin,
    BOOL_OR(elig_walk) AS elig_walk, BOOL_OR(elig_bike) AS elig_bike, BOOL_OR(elig_auto) AS elig_auto
FROM classified
WHERE macro_cat IS NOT NULL
GROUP BY 1, 2, 3, 4;

CREATE OR REPLACE TEMP TABLE tmp_macro_unique_targets AS
SELECT
    target_res11, FIRST(macro_cat ORDER BY macro_cat ASC) AS macro_cat, FIRST(tuple_slug ORDER BY tuple_slug ASC) AS tuple_slug,
    FIRST(x_3812) AS x_3812, FIRST(y_3812) AS y_3812, FIRST(lon) AS lon, FIRST(lat) AS lat, MAX(knn_quota) AS knn_quota,
    BOOL_OR(elig_walk) AS elig_walk, BOOL_OR(elig_bike) AS elig_bike, BOOL_OR(elig_auto) AS elig_auto
FROM tmp_macro_entity_targets GROUP BY 1;

CREATE OR REPLACE TEMP TABLE tmp_macro_srcs_flat AS
SELECT block_res8, parent_res9, origin_res11, lon, lat
FROM tmp_macro_sampled_parents
ORDER BY block_res8 ASC, parent_res9 ASC;

CREATE OR REPLACE TEMP TABLE tmp_macro_tgts_flat AS
WITH blk_centers AS (
    SELECT block_res8, AVG(x_3812) AS bx, AVG(y_3812) AS by FROM tmp_macro_sampled_parents GROUP BY 1
),
best_ent_anchor AS (
    SELECT b.block_res8, e.tuple_slug, e.entity_id, e.target_res11, e.lon, e.lat,
        e.knn_quota, e.knn_safety_margin, e.elig_walk, e.elig_bike, e.elig_auto,
        (e.x_3812 - b.bx)*(e.x_3812 - b.bx) + (e.y_3812 - b.by)*(e.y_3812 - b.by) AS d2
    FROM blk_centers b CROSS JOIN tmp_macro_entity_targets e
    QUALIFY row_number() OVER (PARTITION BY b.block_res8, e.tuple_slug, e.entity_id ORDER BY d2 ASC, e.target_res11 ASC) = 1
),
knn_per_tuple AS (
    SELECT * FROM best_ent_anchor
    QUALIFY row_number() OVER (PARTITION BY block_res8, tuple_slug ORDER BY d2 ASC, entity_id ASC, target_res11 ASC) <= knn_quota + knn_safety_margin
)
SELECT block_res8::BIGINT AS block_res8, target_res11::BIGINT AS target_res11,
    FIRST(lon)::DOUBLE AS lon, FIRST(lat)::DOUBLE AS lat,
    BOOL_OR(elig_walk)::BOOLEAN AS elig_walk, BOOL_OR(elig_bike)::BOOLEAN AS elig_bike, BOOL_OR(elig_auto)::BOOLEAN AS elig_auto
FROM knn_per_tuple GROUP BY 1, 2
ORDER BY block_res8 ASC, MIN(d2) ASC, target_res11 ASC;
