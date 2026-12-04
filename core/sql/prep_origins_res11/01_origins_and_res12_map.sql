-- core/sql/prep_origins_res11/01_origins_and_res12_map.sql
-- [REG-VAL-05], [REG-DL-02], [GLOBAL-ARC-10], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] 1NF H3 Res 12 -> Origin Res 11 anchor election & pure Euclidean offset map.

CREATE OR REPLACE TEMP TABLE tmp_prep_r12_cells AS
WITH topo_win AS (
    SELECT h3_res12::BIGINT AS h3_res12,
        FIRST(h3_res11 ORDER BY dist_to_cell_center_m ASC, class_prio ASC, segment_id ASC)::BIGINT AS h3_res11,
        FIRST(h3_res9 ORDER BY dist_to_cell_center_m ASC, class_prio ASC, segment_id ASC)::BIGINT AS h3_res9,
        FIRST(h3_res8 ORDER BY dist_to_cell_center_m ASC, class_prio ASC, segment_id ASC)::BIGINT AS h3_res8,
        FIRST(segment_id ORDER BY dist_to_cell_center_m ASC, class_prio ASC, segment_id ASC)::VARCHAR AS segment_id,
        FIRST(road_class ORDER BY dist_to_cell_center_m ASC, class_prio ASC, segment_id ASC)::VARCHAR AS road_class,
        FIRST(flow_direction ORDER BY dist_to_cell_center_m ASC, class_prio ASC, segment_id ASC)::VARCHAR AS flow_direction,
        BOOL_OR(COALESCE(is_true_intersection, FALSE))::BOOLEAN AS is_true_intersection,
        MIN(COALESCE(class_prio, 4))::SMALLINT AS class_prio,
        FIRST(ST_Centroid(geometry) ORDER BY dist_to_cell_center_m ASC, class_prio ASC, segment_id ASC) AS topo_pt_3812
    FROM {road_topo_src_expr}
    WHERE h3_res12 > 0 AND geometry IS NOT NULL
    GROUP BY 1
),
base_cells AS (
    SELECT COALESCE(m.h3_res12, t.h3_res12)::BIGINT AS h3_res12,
        COALESCE(NULLIF(t.h3_res11, 0), h3_to_parent_macro(COALESCE(m.h3_res12, t.h3_res12), 11))::BIGINT AS origin_res11,
        COALESCE(NULLIF(m.h3_res9, 0), NULLIF(t.h3_res9, 0), h3_to_parent_macro(COALESCE(m.h3_res12, t.h3_res12), 9))::BIGINT AS h3_res9,
        COALESCE(NULLIF(m.h3_res8, 0), NULLIF(t.h3_res8, 0), h3_to_parent_macro(COALESCE(m.h3_res12, t.h3_res12), 8))::BIGINT AS h3_res8,
        COALESCE(NULLIF(m.segment_id, ''), NULLIF(t.segment_id, ''), 'seg_0')::VARCHAR AS segment_id,
        COALESCE(NULLIF(m.road_class, ''), NULLIF(t.road_class, ''), 'residential')::VARCHAR AS road_class,
        COALESCE(NULLIF(t.flow_direction, ''), {mag_flow_expr}, 'TWOWAY')::VARCHAR AS flow_direction,
        COALESCE(t.is_true_intersection, {mag_int_expr}, FALSE)::BOOLEAN AS is_true_intersection,
        CASE WHEN t.class_prio IS NOT NULL THEN t.class_prio WHEN rm.road_class IS NOT NULL THEN CAST(TRIM(rm.class_prio) AS SMALLINT) ELSE 7 END::SMALLINT AS class_prio,
        COALESCE(ST_Centroid(m.geometry), t.topo_pt_3812) AS pt_3812
    FROM {magnets_src_expr} m
    FULL OUTER JOIN topo_win t ON m.h3_res12 = t.h3_res12
    LEFT JOIN tmp_cfg_road_magnets_30 rm ON LOWER(COALESCE(m.road_class, t.road_class, '')) = LOWER(TRIM(rm.road_class))
    WHERE COALESCE(m.h3_res12, t.h3_res12, 0) > 0 AND COALESCE(ST_Centroid(m.geometry), t.topo_pt_3812) IS NOT NULL
),
with_wgs84 AS (
    SELECT bc.*,
        ST_X(bc.pt_3812)::DOUBLE AS x_3812,
        ST_Y(bc.pt_3812)::DOUBLE AS y_3812,
        ST_X(ST_Transform(bc.pt_3812, '{metric_crs}', 'OGC:CRS84', true))::DOUBLE AS lon,
        ST_Y(ST_Transform(bc.pt_3812, '{metric_crs}', 'OGC:CRS84', true))::DOUBLE AS lat,
        ST_Distance(
            bc.pt_3812,
            ST_Transform(ST_Point(h3_cell_to_lng_udf(bc.origin_res11), h3_cell_to_lat_udf(bc.origin_res11)), 'OGC:CRS84', '{metric_crs}', true)
        )::DOUBLE AS dist_to_res11_center_m
    FROM base_cells bc
)
SELECT * FROM with_wgs84 WHERE {toi_filter_sql};

CREATE OR REPLACE TABLE {out_origins_table} AS
WITH ranked AS (
    SELECT origin_res11, h3_res12 AS anchor_res12, h3_res9, h3_res8, segment_id, road_class,
        flow_direction, is_true_intersection,
        COUNT(*) OVER (PARTITION BY origin_res11)::SMALLINT AS n_child_res12,
        x_3812, y_3812, lon, lat,
        row_number() OVER (
            PARTITION BY origin_res11
            ORDER BY is_true_intersection DESC, (flow_direction = 'TWOWAY') DESC, dist_to_res11_center_m ASC, class_prio ASC, h3_res12 ASC
        ) AS rk
    FROM tmp_prep_r12_cells
)
SELECT origin_res11::BIGINT AS origin_res11, anchor_res12::BIGINT AS anchor_res12,
    h3_res9::BIGINT AS h3_res9, h3_res8::BIGINT AS h3_res8,
    segment_id::VARCHAR AS segment_id, road_class::VARCHAR AS road_class,
    flow_direction::VARCHAR AS flow_direction, is_true_intersection::BOOLEAN AS is_true_intersection,
    n_child_res12::SMALLINT AS n_child_res12,
    x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat
FROM ranked WHERE rk = 1
ORDER BY origin_res11 ASC;

CREATE OR REPLACE TABLE {out_map_table} AS
SELECT c.h3_res12::BIGINT AS h3_res12, c.origin_res11::BIGINT AS origin_res11,
    o.anchor_res12::BIGINT AS anchor_res12, c.h3_res9::BIGINT AS h3_res9, c.h3_res8::BIGINT AS h3_res8,
    c.segment_id::VARCHAR AS segment_id, c.flow_direction::VARCHAR AS flow_direction,
    ROUND(
        SQRT((c.x_3812 - o.x_3812) * (c.x_3812 - o.x_3812) + (c.y_3812 - o.y_3812) * (c.y_3812 - o.y_3812)),
        2
    )::DOUBLE AS d_orig_offset_m
FROM tmp_prep_r12_cells c
JOIN {out_origins_table} o ON c.origin_res11 = o.origin_res11
ORDER BY c.h3_res12 ASC;
