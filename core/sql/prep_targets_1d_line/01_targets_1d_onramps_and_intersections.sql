-- core/sql/prep_targets_1d_line/01_targets_1d_onramps_and_intersections.sql
-- [REG-VAL-05], [REG-VAL-06], [REG-VAL-08], [GLOBAL-ARC-10], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-51] 1NF 1D network entry targets (adaptive GREATEST(250m, onramp_junction_max_dist_m) metric grid hash join).

CREATE OR REPLACE TEMP TABLE tmp_1d_orig_grid AS
SELECT origin_res11, h3_res9, h3_res8, is_true_intersection, x_3812, y_3812, lon, lat, CAST(FLOOR(x_3812 / GREATEST(250.0, {onramp_junction_max_dist_m})) AS BIGINT) AS gx, CAST(FLOOR(y_3812 / GREATEST(250.0, {onramp_junction_max_dist_m})) AS BIGINT) AS gy FROM {origins_res11_expr};

CREATE OR REPLACE TEMP TABLE tmp_1d_onramps AS
WITH h_raw AS (
    SELECT h.entity_id::VARCHAR AS entity_id, h.target_slug::VARCHAR AS tuple_slug, h.target_res12, h3_to_parent_macro(h.target_res12, 11) AS r11, h.target_res9, h.target_res8, h.x_3812, h.y_3812, h.lon, h.lat, CAST(FLOOR(h.x_3812 / GREATEST(250.0, {onramp_junction_max_dist_m})) AS BIGINT) AS gx, CAST(FLOOR(h.y_3812 / GREATEST(250.0, {onramp_junction_max_dist_m})) AS BIGINT) AS gy
    FROM {hw_targets_expr} h JOIN tmp_cfg_routing_tuples_1d cfg ON h.target_slug = TRIM(cfg.tuple_slug)
    WHERE UPPER(TRIM(cfg.geom_family)) = '1D_ENTRY' AND TRIM(cfg.entry_strategy) = 'ONRAMP_JUNCTION_RES11' AND TRIM(cfg.tuple_slug) = TRIM(cfg.canonical_cat_key) AND LOWER(TRIM(cfg.enabled)) = 'true' AND h.target_res12 > 0
),
best_o AS (
    SELECT h.entity_id, h.r11, o.origin_res11, o.h3_res9, o.h3_res8, o.is_true_intersection, o.x_3812, o.y_3812, o.lon, o.lat, ROUND(SQRT((h.x_3812 - o.x_3812)*(h.x_3812 - o.x_3812) + (h.y_3812 - o.y_3812)*(h.y_3812 - o.y_3812)), 2)::DOUBLE AS d_m
    FROM h_raw h CROSS JOIN (VALUES (-1),(0),(1)) dx(dx) CROSS JOIN (VALUES (-1),(0),(1)) dy(dy) JOIN tmp_1d_orig_grid o ON h.gx + dx.dx = o.gx AND h.gy + dy.dy = o.gy
    WHERE ((h.x_3812 - o.x_3812)*(h.x_3812 - o.x_3812) + (h.y_3812 - o.y_3812)*(h.y_3812 - o.y_3812)) <= ({onramp_junction_max_dist_m})*({onramp_junction_max_dist_m})
    QUALIFY row_number() OVER (PARTITION BY h.entity_id, h.r11 ORDER BY d_m ASC, o.origin_res11 ASC) = 1
)
SELECT h.entity_id, h.tuple_slug, COALESCE(o.origin_res11, h.r11)::BIGINT AS target_res11, COALESCE(o.h3_res9, NULLIF(h.target_res9, 0), h3_to_parent_macro(h.target_res12, 9))::BIGINT AS target_res9,
    COALESCE(o.h3_res8, NULLIF(h.target_res8, 0), h3_to_parent_macro(h.target_res12, 8))::BIGINT AS target_res8, COALESCE(o.is_true_intersection, FALSE)::BOOLEAN AS is_true_intersection,
    (o.origin_res11 IS NOT NULL)::BOOLEAN AS is_colocated_origin_res11, COALESCE(o.d_m, 0.0)::DOUBLE AS d_tgt_offset_m, COALESCE(o.x_3812, h.x_3812)::DOUBLE AS x_3812, COALESCE(o.y_3812, h.y_3812)::DOUBLE AS y_3812,
    COALESCE(o.lon, h.lon)::DOUBLE AS lon, COALESCE(o.lat, h.lat)::DOUBLE AS lat, h.x_3812 AS raw_x_3812, h.y_3812 AS raw_y_3812
FROM h_raw h LEFT JOIN best_o o ON h.entity_id = o.entity_id AND h.r11 = o.r11
QUALIFY row_number() OVER (PARTITION BY h.entity_id, h.r11 ORDER BY (o.origin_res11 IS NOT NULL) DESC, d_tgt_offset_m ASC, o.origin_res11 ASC) = 1;

CREATE OR REPLACE TEMP TABLE tmp_1d_axis_candidates AS
WITH r_grid AS (SELECT target_res11, raw_x_3812, raw_y_3812, CAST(FLOOR(raw_x_3812 / GREATEST(250.0, {onramp_junction_max_dist_m})) AS BIGINT) AS gx, CAST(FLOOR(raw_y_3812 / GREATEST(250.0, {onramp_junction_max_dist_m})) AS BIGINT) AS gy FROM tmp_1d_onramps),
axis_raw AS (
    SELECT h.entity_id::VARCHAR AS entity_id, h.target_slug::VARCHAR AS tuple_slug, h.target_res12, h.target_res9, h.target_res8, h.x_3812, h.y_3812, h.lon, h.lat, h3_to_parent_macro(h.target_res12, 11) AS r11, CAST(FLOOR(h.x_3812 / GREATEST(250.0, {onramp_junction_max_dist_m})) AS BIGINT) AS gx, CAST(FLOOR(h.y_3812 / GREATEST(250.0, {onramp_junction_max_dist_m})) AS BIGINT) AS gy
    FROM {hw_targets_expr} h JOIN tmp_cfg_routing_tuples_1d cfg ON h.target_slug = TRIM(cfg.tuple_slug)
    WHERE UPPER(TRIM(cfg.geom_family)) = '1D_ENTRY' AND TRIM(cfg.entry_strategy) = 'ONRAMP_JUNCTION_RES11' AND TRIM(cfg.tuple_slug) != TRIM(cfg.canonical_cat_key) AND LOWER(TRIM(cfg.enabled)) = 'true' AND h.target_res12 > 0
),
near_r11 AS (SELECT DISTINCT target_res11 FROM tmp_1d_onramps),
near_geo AS (
    SELECT DISTINCT a.entity_id, a.target_res12 FROM axis_raw a CROSS JOIN (VALUES (-1),(0),(1)) dx(dx) CROSS JOIN (VALUES (-1),(0),(1)) dy(dy) JOIN r_grid r ON a.gx + dx.dx = r.gx AND a.gy + dy.dy = r.gy
    WHERE ((a.x_3812 - r.raw_x_3812)*(a.x_3812 - r.raw_x_3812) + (a.y_3812 - r.raw_y_3812)*(a.y_3812 - r.raw_y_3812)) <= ({onramp_junction_max_dist_m})*({onramp_junction_max_dist_m})
)
SELECT a.entity_id, a.tuple_slug, a.target_res12, a.r11, a.target_res9, a.target_res8, a.x_3812, a.y_3812, a.lon, a.lat, a.gx, a.gy,
    (n1.target_res11 IS NOT NULL OR n2.entity_id IS NOT NULL) AS has_nearby_onramp, (SELECT COUNT(*) = 0 FROM tmp_1d_onramps) AS no_onramps_in_toi
FROM axis_raw a LEFT JOIN near_r11 n1 ON a.r11 = n1.target_res11 LEFT JOIN near_geo n2 ON a.entity_id = n2.entity_id AND a.target_res12 = n2.target_res12;

CREATE OR REPLACE TEMP TABLE tmp_1d_arterial_candidates AS
SELECT t.segment_id::VARCHAR AS entity_id, TRIM(cfg.tuple_slug)::VARCHAR AS tuple_slug,
    COALESCE(NULLIF(t.h3_res11, 0), h3_to_parent_macro(t.h3_res12, 11))::BIGINT AS target_res11, COALESCE(NULLIF(t.h3_res9, 0), h3_to_parent_macro(t.h3_res12, 9))::BIGINT AS target_res9,
    COALESCE(NULLIF(t.h3_res8, 0), h3_to_parent_macro(t.h3_res12, 8))::BIGINT AS target_res8, COALESCE(t.is_true_intersection, FALSE)::BOOLEAN AS is_true_intersection, (o.origin_res11 IS NOT NULL)::BOOLEAN AS is_colocated_origin_res11,
    ROUND(COALESCE(SQRT((ST_X(ST_Centroid(t.geometry)) - o.x_3812)*(ST_X(ST_Centroid(t.geometry)) - o.x_3812) + (ST_Y(ST_Centroid(t.geometry)) - o.y_3812)*(ST_Y(ST_Centroid(t.geometry)) - o.y_3812)), 0.0), 2)::DOUBLE AS d_tgt_offset_m,
    COALESCE(o.x_3812, ST_X(ST_Centroid(t.geometry)))::DOUBLE AS x_3812, COALESCE(o.y_3812, ST_Y(ST_Centroid(t.geometry)))::DOUBLE AS y_3812,
    COALESCE(o.lon, ST_X(ST_Transform(ST_Centroid(t.geometry), '{metric_crs}', 'OGC:CRS84', true)))::DOUBLE AS lon, COALESCE(o.lat, ST_Y(ST_Transform(ST_Centroid(t.geometry), '{metric_crs}', 'OGC:CRS84', true)))::DOUBLE AS lat
FROM {road_topo_expr} t JOIN tmp_cfg_routing_tuples_1d cfg ON LOWER(t.road_class) = LOWER(TRIM(cfg.primary_cat)) LEFT JOIN tmp_1d_orig_grid o ON COALESCE(NULLIF(t.h3_res11, 0), h3_to_parent_macro(t.h3_res12, 11)) = o.origin_res11
WHERE {has_topo_sql} AND UPPER(TRIM(cfg.geom_family)) = '1D_ENTRY' AND TRIM(cfg.entry_strategy) = 'TRUE_INTERSECTION_RES11' AND LOWER(TRIM(cfg.enabled)) = 'true' AND t.h3_res12 > 0
UNION ALL
SELECT h.entity_id::VARCHAR AS entity_id, h.target_slug::VARCHAR AS tuple_slug, COALESCE(o.origin_res11, h3_to_parent_macro(h.target_res12, 11))::BIGINT AS target_res11,
    COALESCE(o.h3_res9, NULLIF(h.target_res9, 0), h3_to_parent_macro(h.target_res12, 9))::BIGINT AS target_res9, COALESCE(o.h3_res8, NULLIF(h.target_res8, 0), h3_to_parent_macro(h.target_res12, 8))::BIGINT AS target_res8,
    TRUE::BOOLEAN AS is_true_intersection, (o.origin_res11 IS NOT NULL)::BOOLEAN AS is_colocated_origin_res11, 0.0::DOUBLE AS d_tgt_offset_m,
    COALESCE(o.x_3812, h.x_3812)::DOUBLE AS x_3812, COALESCE(o.y_3812, h.y_3812)::DOUBLE AS y_3812, COALESCE(o.lon, h.lon)::DOUBLE AS lon, COALESCE(o.lat, h.lat)::DOUBLE AS lat
FROM {hw_targets_expr} h JOIN tmp_cfg_routing_tuples_1d cfg ON h.target_slug = TRIM(cfg.tuple_slug) LEFT JOIN tmp_1d_orig_grid o ON h3_to_parent_macro(h.target_res12, 11) = o.origin_res11
WHERE NOT {has_topo_sql} AND UPPER(TRIM(cfg.geom_family)) = '1D_ENTRY' AND TRIM(cfg.entry_strategy) = 'TRUE_INTERSECTION_RES11' AND LOWER(TRIM(cfg.enabled)) = 'true' AND h.target_res12 > 0;

CREATE OR REPLACE TABLE {out_targets_1d_table} AS
WITH axis_ok AS (SELECT * FROM tmp_1d_axis_candidates WHERE has_nearby_onramp OR no_onramps_in_toi),
axis_best_o AS (
    SELECT a.entity_id, a.r11, o.origin_res11, o.h3_res9, o.h3_res8, o.is_true_intersection, o.x_3812, o.y_3812, o.lon, o.lat, ROUND(SQRT((a.x_3812 - o.x_3812)*(a.x_3812 - o.x_3812) + (a.y_3812 - o.y_3812)*(a.y_3812 - o.y_3812)), 2)::DOUBLE AS d_m
    FROM axis_ok a CROSS JOIN (VALUES (-1),(0),(1)) dx(dx) CROSS JOIN (VALUES (-1),(0),(1)) dy(dy) JOIN tmp_1d_orig_grid o ON a.gx + dx.dx = o.gx AND a.gy + dy.dy = o.gy
    WHERE ((a.x_3812 - o.x_3812)*(a.x_3812 - o.x_3812) + (a.y_3812 - o.y_3812)*(a.y_3812 - o.y_3812)) <= ({onramp_junction_max_dist_m})*({onramp_junction_max_dist_m})
    QUALIFY row_number() OVER (PARTITION BY a.entity_id, a.r11 ORDER BY d_m ASC, o.origin_res11 ASC) = 1
),
all_qualified AS (
    SELECT entity_id, tuple_slug, target_res11, target_res9, target_res8, is_true_intersection, is_colocated_origin_res11, d_tgt_offset_m, x_3812, y_3812, lon, lat FROM tmp_1d_onramps
    UNION ALL
    SELECT a.entity_id, a.tuple_slug, COALESCE(o.origin_res11, a.r11)::BIGINT AS target_res11, COALESCE(o.h3_res9, NULLIF(a.target_res9, 0), h3_to_parent_macro(a.target_res12, 9))::BIGINT AS target_res9,
        COALESCE(o.h3_res8, NULLIF(a.target_res8, 0), h3_to_parent_macro(a.target_res12, 8))::BIGINT AS target_res8, COALESCE(o.is_true_intersection, FALSE)::BOOLEAN AS is_true_intersection, (o.origin_res11 IS NOT NULL)::BOOLEAN AS is_colocated_origin_res11,
        COALESCE(o.d_m, 0.0)::DOUBLE AS d_tgt_offset_m, COALESCE(o.x_3812, a.x_3812)::DOUBLE AS x_3812, COALESCE(o.y_3812, a.y_3812)::DOUBLE AS y_3812, COALESCE(o.lon, a.lon)::DOUBLE AS lon, COALESCE(o.lat, a.lat)::DOUBLE AS lat
    FROM axis_ok a LEFT JOIN axis_best_o o ON a.entity_id = o.entity_id AND a.r11 = o.r11
    QUALIFY row_number() OVER (PARTITION BY a.entity_id, a.r11 ORDER BY (o.origin_res11 IS NOT NULL) DESC, d_tgt_offset_m ASC, o.origin_res11 ASC) = 1
    UNION ALL
    SELECT entity_id, tuple_slug, target_res11, target_res9, target_res8, is_true_intersection, is_colocated_origin_res11, d_tgt_offset_m, x_3812, y_3812, lon, lat FROM tmp_1d_arterial_candidates WHERE is_true_intersection
),
dedup AS (
    SELECT q.entity_id::VARCHAR AS entity_id, q.tuple_slug::VARCHAR AS tuple_slug, TRIM(cfg.entry_strategy)::VARCHAR AS entry_strategy, q.target_res11::BIGINT AS target_res11, q.target_res9::BIGINT AS target_res9, q.target_res8::BIGINT AS target_res8,
        q.is_true_intersection::BOOLEAN AS is_true_intersection, q.is_colocated_origin_res11::BOOLEAN AS is_colocated_origin_res11, q.d_tgt_offset_m::DOUBLE AS d_tgt_offset_m, q.x_3812::DOUBLE AS x_3812, q.y_3812::DOUBLE AS y_3812, q.lon::DOUBLE AS lon, q.lat::DOUBLE AS lat,
        TRIM(cfg.walk_s_m)::VARCHAR AS walk_s_m, TRIM(cfg.bike_s_m)::VARCHAR AS bike_s_m, TRIM(cfg.tc_s_m)::VARCHAR AS tc_s_m, TRIM(cfg.auto_s_m)::VARCHAR AS auto_s_m
    FROM all_qualified q JOIN tmp_cfg_routing_tuples_1d cfg ON q.tuple_slug = TRIM(cfg.tuple_slug)
    WHERE UPPER(TRIM(cfg.geom_family)) = '1D_ENTRY' AND LOWER(TRIM(cfg.enabled)) = 'true' AND TRIM(cfg.routing_stratum) = 'STRATUM_0_DISCRETE_POLE'
    QUALIFY row_number() OVER (PARTITION BY q.tuple_slug, q.target_res11 ORDER BY q.is_true_intersection DESC, q.is_colocated_origin_res11 DESC, q.d_tgt_offset_m ASC, q.entity_id ASC) = 1
)
SELECT * FROM dedup ORDER BY target_res11 ASC, tuple_slug ASC, entity_id ASC;
