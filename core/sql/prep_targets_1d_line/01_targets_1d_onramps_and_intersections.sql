-- core/sql/prep_targets_1d_line/01_targets_1d_onramps_and_intersections.sql
-- VERSION ID: 04
-- [REG-VAL-05], [REG-VAL-06], [REG-VAL-08], [GLOBAL-ARC-10], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] 1NF 1D network entry targets (onramp junctions vs true intersections).

CREATE OR REPLACE TEMP TABLE tmp_1d_onramps AS
SELECT h.entity_id::VARCHAR AS entity_id, h.target_slug::VARCHAR AS tuple_slug,
    COALESCE(o.origin_res11, h3_to_parent_macro(h.target_res12, 11))::BIGINT AS target_res11,
    COALESCE(o.h3_res9, NULLIF(h.target_res9, 0), h3_to_parent_macro(h.target_res12, 9))::BIGINT AS target_res9,
    COALESCE(o.h3_res8, NULLIF(h.target_res8, 0), h3_to_parent_macro(h.target_res12, 8))::BIGINT AS target_res8,
    COALESCE(o.is_true_intersection, FALSE)::BOOLEAN AS is_true_intersection,
    (o.origin_res11 IS NOT NULL)::BOOLEAN AS is_colocated_origin_res11,
    ROUND(COALESCE(SQRT((h.x_3812 - o.x_3812)*(h.x_3812 - o.x_3812) + (h.y_3812 - o.y_3812)*(h.y_3812 - o.y_3812)), 0.0), 2)::DOUBLE AS d_tgt_offset_m,
    COALESCE(o.x_3812, h.x_3812)::DOUBLE AS x_3812, COALESCE(o.y_3812, h.y_3812)::DOUBLE AS y_3812,
    COALESCE(o.lon, h.lon)::DOUBLE AS lon, COALESCE(o.lat, h.lat)::DOUBLE AS lat,
    h.x_3812 AS raw_x_3812, h.y_3812 AS raw_y_3812
FROM {hw_targets_expr} h
LEFT JOIN {origins_res11_expr} o
  ON SQRT((h.x_3812 - o.x_3812)*(h.x_3812 - o.x_3812) + (h.y_3812 - o.y_3812)*(h.y_3812 - o.y_3812)) <= {onramp_junction_max_dist_m}
WHERE h.target_slug = 'highway_motorway_onramp' AND h.target_res12 > 0
QUALIFY row_number() OVER (
    PARTITION BY h.entity_id, h3_to_parent_macro(h.target_res12, 11)
    ORDER BY (o.origin_res11 IS NOT NULL) DESC, d_tgt_offset_m ASC, o.origin_res11 ASC
) = 1;

CREATE OR REPLACE TEMP TABLE tmp_1d_axis_candidates AS
SELECT h.entity_id::VARCHAR AS entity_id, h.target_slug::VARCHAR AS tuple_slug,
    h.target_res12, h.target_res9, h.target_res8, h.x_3812, h.y_3812, h.lon, h.lat,
    EXISTS (
        SELECT 1 FROM tmp_1d_onramps r
        WHERE h3_to_parent_macro(h.target_res12, 11) = r.target_res11
           OR SQRT((h.x_3812 - r.raw_x_3812)*(h.x_3812 - r.raw_x_3812) + (h.y_3812 - r.raw_y_3812)*(h.y_3812 - r.raw_y_3812)) <= {onramp_junction_max_dist_m}
    ) AS has_nearby_onramp,
    NOT EXISTS (SELECT 1 FROM tmp_1d_onramps) AS no_onramps_in_toi
FROM {hw_targets_expr} h
WHERE h.target_slug = 'highway_motorway_axis' AND h.target_res12 > 0;

CREATE OR REPLACE TEMP TABLE tmp_1d_arterial_candidates AS
SELECT t.segment_id::VARCHAR AS entity_id,
    CASE WHEN t.road_class = 'primary' THEN 'highway_primary_road' ELSE 'highway_secondary_road' END::VARCHAR AS tuple_slug,
    COALESCE(NULLIF(t.h3_res11, 0), h3_to_parent_macro(t.h3_res12, 11))::BIGINT AS target_res11,
    COALESCE(NULLIF(t.h3_res9, 0), h3_to_parent_macro(t.h3_res12, 9))::BIGINT AS target_res9,
    COALESCE(NULLIF(t.h3_res8, 0), h3_to_parent_macro(t.h3_res12, 8))::BIGINT AS target_res8,
    COALESCE(t.is_true_intersection, FALSE)::BOOLEAN AS is_true_intersection,
    (o.origin_res11 IS NOT NULL)::BOOLEAN AS is_colocated_origin_res11,
    ROUND(COALESCE(SQRT((ST_X(ST_Centroid(t.geometry)) - o.x_3812)*(ST_X(ST_Centroid(t.geometry)) - o.x_3812) + (ST_Y(ST_Centroid(t.geometry)) - o.y_3812)*(ST_Y(ST_Centroid(t.geometry)) - o.y_3812)), 0.0), 2)::DOUBLE AS d_tgt_offset_m,
    COALESCE(o.x_3812, ST_X(ST_Centroid(t.geometry)))::DOUBLE AS x_3812,
    COALESCE(o.y_3812, ST_Y(ST_Centroid(t.geometry)))::DOUBLE AS y_3812,
    COALESCE(o.lon, ST_X(ST_Transform(ST_Centroid(t.geometry), 'EPSG:3812', 'OGC:CRS84', true)))::DOUBLE AS lon,
    COALESCE(o.lat, ST_Y(ST_Transform(ST_Centroid(t.geometry), 'EPSG:3812', 'OGC:CRS84', true)))::DOUBLE AS lat
FROM {road_topo_expr} t
LEFT JOIN {origins_res11_expr} o ON COALESCE(NULLIF(t.h3_res11, 0), h3_to_parent_macro(t.h3_res12, 11)) = o.origin_res11
WHERE {has_topo_sql} AND t.road_class IN ('primary', 'secondary') AND t.h3_res12 > 0
UNION ALL
SELECT h.entity_id::VARCHAR AS entity_id, h.target_slug::VARCHAR AS tuple_slug,
    COALESCE(o.origin_res11, h3_to_parent_macro(h.target_res12, 11))::BIGINT AS target_res11,
    COALESCE(o.h3_res9, NULLIF(h.target_res9, 0), h3_to_parent_macro(h.target_res12, 9))::BIGINT AS target_res9,
    COALESCE(o.h3_res8, NULLIF(h.target_res8, 0), h3_to_parent_macro(h.target_res12, 8))::BIGINT AS target_res8,
    TRUE::BOOLEAN AS is_true_intersection, (o.origin_res11 IS NOT NULL)::BOOLEAN AS is_colocated_origin_res11,
    0.0::DOUBLE AS d_tgt_offset_m, COALESCE(o.x_3812, h.x_3812)::DOUBLE AS x_3812,
    COALESCE(o.y_3812, h.y_3812)::DOUBLE AS y_3812, COALESCE(o.lon, h.lon)::DOUBLE AS lon, COALESCE(o.lat, h.lat)::DOUBLE AS lat
FROM {hw_targets_expr} h
LEFT JOIN {origins_res11_expr} o ON h3_to_parent_macro(h.target_res12, 11) = o.origin_res11
WHERE NOT {has_topo_sql} AND h.target_slug IN ('highway_primary_road', 'highway_secondary_road') AND h.target_res12 > 0;

CREATE OR REPLACE TABLE {out_targets_1d_table} AS
WITH all_qualified AS (
    SELECT entity_id, tuple_slug, target_res11, target_res9, target_res8,
        is_true_intersection, is_colocated_origin_res11, d_tgt_offset_m, x_3812, y_3812, lon, lat
    FROM tmp_1d_onramps
    UNION ALL
    SELECT a.entity_id, a.tuple_slug,
        COALESCE(o.origin_res11, h3_to_parent_macro(a.target_res12, 11))::BIGINT AS target_res11,
        COALESCE(o.h3_res9, NULLIF(a.target_res9, 0), h3_to_parent_macro(a.target_res12, 9))::BIGINT AS target_res9,
        COALESCE(o.h3_res8, NULLIF(a.target_res8, 0), h3_to_parent_macro(a.target_res12, 8))::BIGINT AS target_res8,
        COALESCE(o.is_true_intersection, FALSE)::BOOLEAN AS is_true_intersection,
        (o.origin_res11 IS NOT NULL)::BOOLEAN AS is_colocated_origin_res11,
        ROUND(COALESCE(SQRT((a.x_3812 - o.x_3812)*(a.x_3812 - o.x_3812) + (a.y_3812 - o.y_3812)*(a.y_3812 - o.y_3812)), 0.0), 2)::DOUBLE AS d_tgt_offset_m,
        COALESCE(o.x_3812, a.x_3812)::DOUBLE AS x_3812, COALESCE(o.y_3812, a.y_3812)::DOUBLE AS y_3812,
        COALESCE(o.lon, a.lon)::DOUBLE AS lon, COALESCE(o.lat, a.lat)::DOUBLE AS lat
    FROM tmp_1d_axis_candidates a
    LEFT JOIN {origins_res11_expr} o
      ON SQRT((a.x_3812 - o.x_3812)*(a.x_3812 - o.x_3812) + (a.y_3812 - o.y_3812)*(a.y_3812 - o.y_3812)) <= {onramp_junction_max_dist_m}
    WHERE a.has_nearby_onramp OR a.no_onramps_in_toi
    QUALIFY row_number() OVER (
        PARTITION BY a.entity_id, h3_to_parent_macro(a.target_res12, 11)
        ORDER BY (o.origin_res11 IS NOT NULL) DESC, d_tgt_offset_m ASC, o.origin_res11 ASC
    ) = 1
    UNION ALL
    SELECT entity_id, tuple_slug, target_res11, target_res9, target_res8,
        is_true_intersection, is_colocated_origin_res11, d_tgt_offset_m, x_3812, y_3812, lon, lat
    FROM tmp_1d_arterial_candidates WHERE is_true_intersection
),
dedup AS (
    SELECT q.entity_id::VARCHAR AS entity_id, q.tuple_slug::VARCHAR AS tuple_slug,
        TRIM(cfg.entry_strategy)::VARCHAR AS entry_strategy,
        q.target_res11::BIGINT AS target_res11, q.target_res9::BIGINT AS target_res9, q.target_res8::BIGINT AS target_res8,
        q.is_true_intersection::BOOLEAN AS is_true_intersection, q.is_colocated_origin_res11::BOOLEAN AS is_colocated_origin_res11,
        q.d_tgt_offset_m::DOUBLE AS d_tgt_offset_m, q.x_3812::DOUBLE AS x_3812, q.y_3812::DOUBLE AS y_3812,
        q.lon::DOUBLE AS lon, q.lat::DOUBLE AS lat,
        TRIM(cfg.walk_s_m)::VARCHAR AS walk_s_m, TRIM(cfg.bike_s_m)::VARCHAR AS bike_s_m,
        TRIM(cfg.tc_s_m)::VARCHAR AS tc_s_m, TRIM(cfg.auto_s_m)::VARCHAR AS auto_s_m
    FROM all_qualified q
    JOIN tmp_cfg_routing_tuples_1d cfg ON q.tuple_slug = TRIM(cfg.tuple_slug)
    WHERE UPPER(TRIM(cfg.geom_family)) = '1D_ENTRY' AND LOWER(TRIM(cfg.enabled)) = 'true' AND TRIM(cfg.routing_stratum) = 'STRATUM_0_DISCRETE_POLE'
    QUALIFY row_number() OVER (
        PARTITION BY q.tuple_slug, q.target_res11
        ORDER BY q.is_true_intersection DESC, q.is_colocated_origin_res11 DESC, q.d_tgt_offset_m ASC, q.entity_id ASC
    ) = 1
)
SELECT * FROM dedup ORDER BY tuple_slug ASC, target_res11 ASC;
