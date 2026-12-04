-- core/sql/compute_tt_matrix_res12/01_targets_and_parents.sql
-- [REG-VAL-05], [REG-VAL-06], [REG-VAL-08], [GLOBAL-ARC-10], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] 1NF H3 Res 12 road magnets and CSV-driven unified targets.

CREATE OR REPLACE TEMP TABLE tmp_tt_origins_r11 AS
SELECT o.origin_res11::BIGINT AS origin_res11, o.anchor_res12::BIGINT AS anchor_res12,
    COALESCE(NULLIF(o.h3_res9, 0), h3_to_parent_macro(o.origin_res11, 9))::BIGINT AS h3_res9,
    o.x_3812::DOUBLE AS x_3812, o.y_3812::DOUBLE AS y_3812, o.lon::DOUBLE AS lon, o.lat::DOUBLE AS lat
FROM {origins_res11_expr} o WHERE o.origin_res11 IS NOT NULL AND o.origin_res11 > 0;

CREATE OR REPLACE TEMP TABLE tmp_tt_road_magnets AS
SELECT m.h3_res12::BIGINT AS h3_res12, m.h3_res11::BIGINT AS h3_res11,
    COALESCE(NULLIF(m.h3_res9, 0), h3_to_parent_macro(m.h3_res12, 9))::BIGINT AS h3_res9,
    COALESCE(NULLIF(m.h3_res8, 0), h3_to_parent_macro(m.h3_res12, 8))::BIGINT AS h3_res8,
    COALESCE(m.street_fr, 'UNKNOWN')::VARCHAR AS street_fr, COALESCE(m.road_class, 'residential')::VARCHAR AS road_class,
    COALESCE(n.dist_motorway_track_m, m.dist_motorway_track_m, {fb_mw})::DOUBLE AS dist_motorway_track_m,
    COALESCE(n.dist_primary_track_m, m.dist_primary_track_m, {fb_pr})::DOUBLE AS dist_primary_track_m,
    COALESCE(n.dist_rail_track_m, m.dist_rail_track_m, {fb_rl})::DOUBLE AS dist_rail_track_m,
    COALESCE(n.dist_tram_track_m, m.dist_tram_track_m, {fb_tr})::DOUBLE AS dist_tram_track_m,
    COALESCE(n.dist_park_perim_m, m.dist_park_perim_m, {fb_pk})::DOUBLE AS dist_park_perim_m,
    COALESCE(n.dist_campus_perim_m, m.dist_campus_perim_m, {fb_cp})::DOUBLE AS dist_campus_perim_m,
    ST_X(ST_Centroid(m.geometry))::DOUBLE AS x_3812, ST_Y(ST_Centroid(m.geometry))::DOUBLE AS y_3812,
    ST_X(ST_Transform(ST_Centroid(m.geometry), '{metric_crs}', 'OGC:CRS84', true))::DOUBLE AS lon,
    ST_Y(ST_Transform(ST_Centroid(m.geometry), '{metric_crs}', 'OGC:CRS84', true))::DOUBLE AS lat,
    ROUND(COALESCE(om.d_orig_offset_m, 0.0), 1)::DOUBLE AS dist_to_parent_anchor_m,
    COALESCE(ps.gravity_scale_ratio_n1_n2, 0.0)::DOUBLE AS gravity_scale_ratio_n1_n2,
    COALESCE(ps.gravity_scale_ratio_n2_n3, 0.0)::DOUBLE AS gravity_scale_ratio_n2_n3
FROM {magnet_index_expr} m
LEFT JOIN {nuisances_expr} n ON m.h3_res12 = n.h3_res12
LEFT JOIN {origin_map_expr} om ON m.h3_res12 = om.h3_res12
LEFT JOIN {pyramid_scores_expr} ps ON m.h3_res12 = ps.h3_res12
WHERE m.h3_res12 IS NOT NULL AND m.h3_res12 > 0;

CREATE OR REPLACE TEMP TABLE tmp_tt_raw_targets AS
WITH routed_slugs AS (
    SELECT DISTINCT tuple_slug FROM (
        SELECT tuple_slug FROM {targets_0d_expr} UNION ALL SELECT tuple_slug FROM {targets_1d_expr}
        UNION ALL SELECT tuple_slug FROM {targets_2d_s1_expr} UNION ALL SELECT tuple_slug FROM {targets_2d_sn_expr}
    )
)
SELECT u.entity_id::VARCHAR AS entity_id, u.tuple_slug::VARCHAR AS tuple_slug,
    u.entity_role::VARCHAR AS entity_role, COALESCE(u.label, u.tuple_slug)::VARCHAR AS label,
    COALESCE(NULLIF(o.anchor_res12, 0), h3_latlng_to_cell_udf(u.lat, u.lon, 12))::BIGINT AS target_res12,
    u.x_3812::DOUBLE AS x_3812, u.y_3812::DOUBLE AS y_3812, u.entity_weight::INTEGER AS entity_weight, 1::TINYINT AS src_prio
FROM (
    SELECT entity_id, tuple_slug, entity_role, label, target_res11 AS anchor_res11, x_3812, y_3812, lon, lat, 1::INTEGER AS entity_weight FROM {targets_0d_expr} WHERE entity_role != 'NMS_POLE'
    UNION ALL SELECT entity_id, tuple_slug, entity_role, label, target_res11 AS anchor_res11, x_3812, y_3812, lon, lat, 1::INTEGER AS entity_weight FROM {targets_0d_expr} WHERE entity_role = 'NMS_POLE' AND (SELECT COUNT(*) FROM {elected_poles_expr}) = 0
    UNION ALL SELECT entity_id, tuple_slug, 'HIGHWAY_ACCESS' AS entity_role, tuple_slug AS label, target_res11 AS anchor_res11, x_3812, y_3812, lon, lat, 1::INTEGER AS entity_weight FROM {targets_1d_expr}
    UNION ALL SELECT entity_id, tuple_slug, entity_role, label, anchor_res11, x_3812, y_3812, lon, lat, 1::INTEGER AS entity_weight FROM {targets_2d_s1_expr}
    UNION ALL SELECT entity_id, tuple_slug, entity_role, label, anchor_res11, x_3812, y_3812, lon, lat, 1::INTEGER AS entity_weight FROM {targets_2d_sn_expr}
    UNION ALL SELECT p.pole_id AS entity_id, p.pole_stratum_slug AS tuple_slug, 'NMS_POLE' AS entity_role, p.pole_stratum_slug AS label, p.target_res11 AS anchor_res11, p.x_3812, p.y_3812, p.lon, p.lat, GREATEST(1, COALESCE(p.entity_count_in_ring3, 1))::INTEGER AS entity_weight FROM {elected_poles_expr} p
) u LEFT JOIN tmp_tt_origins_r11 o ON u.anchor_res11 = o.origin_res11
UNION ALL
SELECT f.entity_id::VARCHAR AS entity_id, f.tuple_slug::VARCHAR AS tuple_slug,
    f.entity_role::VARCHAR AS entity_role, COALESCE(f.name_fr, f.name_nl, f.tuple_slug)::VARCHAR AS label,
    m.h3_res12 AS target_res12, m.x_3812, m.y_3812, 1::INTEGER AS entity_weight, 2::TINYINT AS src_prio
FROM {magnet_features_expr} f JOIN tmp_tt_road_magnets m ON f.h3_res12 = m.h3_res12
WHERE COALESCE(f.primary_cat, '') != 'green_space_unnamed'
  AND f.tuple_slug NOT IN (SELECT DISTINCT TRIM(h.tuple_slug) FROM tmp_cfg_targets_0d_hygiene_38 h WHERE LOWER(TRIM(h.enabled)) = 'true' AND LOWER(TRIM(h.guard_in_tt_matrix)) = 'true')
  AND f.tuple_slug NOT IN (SELECT tuple_slug FROM routed_slugs)
UNION ALL
SELECT h.entity_id::VARCHAR AS entity_id, h.target_slug::VARCHAR AS tuple_slug,
    'HIGHWAY_ACCESS'::VARCHAR AS entity_role, h.target_slug::VARCHAR AS label,
    h.target_res12::BIGINT AS target_res12, h.x_3812::DOUBLE AS x_3812, h.y_3812::DOUBLE AS y_3812, 1::INTEGER AS entity_weight, 3::TINYINT AS src_prio
FROM {hw_targets_expr} h;

CREATE OR REPLACE TEMP TABLE tmp_tt_tgt_coords AS
SELECT target_res12,
    FIRST(x_3812 ORDER BY src_prio ASC, x_3812 ASC NULLS LAST, y_3812 ASC NULLS LAST)::DOUBLE AS x_3812,
    FIRST(y_3812 ORDER BY src_prio ASC, x_3812 ASC NULLS LAST, y_3812 ASC NULLS LAST)::DOUBLE AS y_3812
FROM tmp_tt_raw_targets WHERE target_res12 IS NOT NULL AND target_res12 > 0 GROUP BY 1;

CREATE OR REPLACE TEMP TABLE tmp_tt_entity_targets AS
WITH classified AS (
    SELECT rt.target_res12, rt.tuple_slug, rt.entity_id,
        FIRST(rt.label ORDER BY rt.src_prio ASC, rt.label ASC NULLS LAST, rt.x_3812 ASC NULLS LAST, rt.y_3812 ASC NULLS LAST) AS label,
        FIRST(rt.x_3812 ORDER BY rt.src_prio ASC, rt.label ASC NULLS LAST, rt.x_3812 ASC NULLS LAST, rt.y_3812 ASC NULLS LAST) AS x_3812,
        FIRST(rt.y_3812 ORDER BY rt.src_prio ASC, rt.label ASC NULLS LAST, rt.x_3812 ASC NULLS LAST, rt.y_3812 ASC NULLS LAST) AS y_3812,
        CASE WHEN TRIM(cfg.canonical_cat_key) != 'NONE' THEN TRIM(cfg.canonical_cat_key) ELSE NULL END::VARCHAR AS cat_key,
        COALESCE(TRIM(wi.gravity_group) = 'food_walk', FALSE)::BOOLEAN AS is_food_slug,
        MAX(rt.entity_weight)::INTEGER AS entity_weight
    FROM tmp_tt_raw_targets rt
    LEFT JOIN tmp_cfg_routing_tuples_38 cfg ON rt.tuple_slug = TRIM(cfg.tuple_slug)
    LEFT JOIN tmp_cfg_wide_iso_38 wi ON rt.tuple_slug = TRIM(wi.tuple_slug)
    WHERE rt.target_res12 IS NOT NULL AND rt.target_res12 > 0
    GROUP BY 1, 2, 3, 7, 8
)
SELECT target_res12, tuple_slug, entity_id,
    DENSE_RANK() OVER (ORDER BY entity_id ASC)::INTEGER AS entity_idx,
    cat_key, is_food_slug, entity_weight, label, x_3812, y_3812
FROM classified WHERE cat_key IS NOT NULL OR is_food_slug;
DROP TABLE IF EXISTS tmp_tt_raw_targets;
