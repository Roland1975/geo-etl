-- core/sql/build_road_magnets_res12/01_road_topo_and_magnets.sql
-- [REG-SUPER-01], [GLOBAL-ARC-10] & [GLOBAL-ARC-49] 1:N H3 Res 12 road topology, flow_direction, true intersections & 1:1 magnets.

CREATE OR REPLACE TEMP TABLE tmp_merged_roads AS
WITH raw_seg AS (
    SELECT {road_id_expr}::VARCHAR AS segment_id,
        CASE WHEN LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) IN (SELECT LOWER(TRIM(road_class)) FROM tmp_cfg_road_magnets WHERE LOWER(TRIM(enabled)) = 'true' AND TRIM(highway_entry_rule_enum) = 'AXIS_SAMPLE_RES11') AND LOWER(COALESCE(CAST(misc.subclass AS VARCHAR), '')) = 'link'
             THEN LOWER(CAST(misc.class AS VARCHAR)) || '_link' ELSE LOWER(COALESCE(CAST(misc.class AS VARCHAR), 'unclassified')) END AS eff_road_class,
        COALESCE(NULLIF(TRIM(CAST(misc.subclass AS VARCHAR)), ''), LOWER(COALESCE(CAST(misc.class AS VARCHAR), 'unclassified'))) AS road_subclass,
        {flow_dir_expr} AS flow_dir, {conn_ids_expr} AS conn_ids, {st_fr_expr} AS street_fr, {st_nl_expr} AS street_nl, {speed_expr} AS seg_speed_kmh, {cobble_expr} AS is_cobble, geometry
    FROM {road_src_expr} WHERE geometry IS NOT NULL AND COALESCE(CAST(misc.subclass AS VARCHAR), '') NOT IN ({exclude_road_subclasses_in})
),
raw_hab AS (
    SELECT r.segment_id, r.eff_road_class AS road_class, r.road_subclass, CAST(TRIM(cfg.class_prio) AS SMALLINT) AS class_prio,
        CAST(TRIM(cfg.default_speed_kmh) AS SMALLINT) AS cfg_speed_kmh, CASE WHEN CAST(TRIM(cfg.densify_step_m) AS DOUBLE) > 0.0 THEN CAST(TRIM(cfg.densify_step_m) AS DOUBLE) ELSE {road_densify_step_m} END AS densify_step_m,
        r.flow_dir, r.conn_ids, r.street_fr, r.street_nl, r.seg_speed_kmh, r.is_cobble, r.geometry
    FROM raw_seg r JOIN tmp_cfg_road_magnets cfg ON r.eff_road_class = LOWER(TRIM(cfg.road_class))
    WHERE LOWER(TRIM(cfg.enabled)) = 'true' AND LOWER(TRIM(cfg.is_habitable_magnet)) = 'true'
),
grouped AS (
    SELECT segment_id, FIRST(road_class ORDER BY class_prio ASC, road_class ASC) AS road_class, FIRST(road_subclass ORDER BY class_prio ASC, road_subclass ASC) AS road_subclass, MIN(class_prio)::SMALLINT AS class_prio,
        FIRST(cfg_speed_kmh ORDER BY class_prio ASC) AS cfg_speed_kmh, FIRST(densify_step_m ORDER BY class_prio ASC) AS densify_step_m,
        FIRST(flow_dir ORDER BY CASE flow_dir WHEN 'PEDESTRIAN_ONLY' THEN 1 WHEN 'ONEWAY_REV' THEN 2 WHEN 'ONEWAY_FWD' THEN 3 ELSE 4 END) AS flow_direction,
        list_distinct(list_filter(flatten(list(conn_ids)), lambda x: x IS NOT NULL AND x != '')) AS conn_ids,
        FIRST(street_fr ORDER BY class_prio ASC, street_fr ASC) FILTER (WHERE street_fr IS NOT NULL) AS street_fr, FIRST(street_nl ORDER BY class_prio ASC, street_nl ASC) FILTER (WHERE street_nl IS NOT NULL) AS street_nl,
        MAX(seg_speed_kmh)::SMALLINT AS raw_speed_kmh, BOOL_OR(COALESCE(is_cobble, FALSE)) AS is_cobblestone_seg, ST_Multi(ST_LineMerge(ST_Union_Agg(geometry)))::GEOMETRY('{metric_crs}') AS geometry
    FROM raw_hab GROUP BY segment_id
)
SELECT segment_id, road_class, road_subclass, class_prio, densify_step_m,
    CASE WHEN road_class = 'pedestrian' THEN 'PEDESTRIAN_ONLY' ELSE COALESCE(flow_direction, 'TWOWAY') END::VARCHAR AS flow_direction,
    conn_ids, street_fr, street_nl, norm_lex(street_fr) AS street_norm_fr, norm_lex(street_nl) AS street_norm_nl,
    COALESCE(raw_speed_kmh, cfg_speed_kmh)::SMALLINT AS max_speed_kmh, COALESCE(is_cobblestone_seg, FALSE)::BOOLEAN AS is_cobblestone_seg, geometry
FROM grouped WHERE geometry IS NOT NULL AND ST_IsEmpty(geometry) = FALSE;

CREATE OR REPLACE TEMP TABLE tmp_road_topo AS
WITH dumped AS (SELECT segment_id, ST_Transform(ST_GeomFromWKB(unnest(ST_SegmentizeDumpPoints_UDF(ST_AsWKB(geometry), densify_step_m))), '{metric_crs}', 'OGC:CRS84', true) AS pt_wgs84 FROM tmp_merged_roads),
distinct_pairs AS (SELECT DISTINCT h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), 12)::BIGINT AS h3_res12, segment_id FROM dumped WHERE pt_wgs84 IS NOT NULL),
r12_centers AS (
    SELECT h3_res12, ST_Transform(ST_Point(h3_cell_to_lng_udf(h3_res12), h3_cell_to_lat_udf(h3_res12)), 'OGC:CRS84', '{metric_crs}', true) AS c12_pt
    FROM (SELECT DISTINCT h3_res12 FROM distinct_pairs WHERE h3_res12 > 0)
),
cand_pts AS (
    SELECT dp.h3_res12, h3_to_parent_macro(dp.h3_res12, 11)::BIGINT AS h3_res11, h3_to_parent_macro(dp.h3_res12, 9)::BIGINT AS h3_res9, h3_to_parent_macro(dp.h3_res12, 8)::BIGINT AS h3_res8,
        r.segment_id, r.road_class, r.road_subclass, r.class_prio, r.flow_direction, r.conn_ids, r.max_speed_kmh, r.is_cobblestone_seg, r.street_fr, r.street_nl, r.street_norm_fr, r.street_norm_nl,
        ST_ClosestPoint(r.geometry, c.c12_pt) AS closest_pt_3812, c.c12_pt
    FROM distinct_pairs dp JOIN tmp_merged_roads r ON dp.segment_id = r.segment_id JOIN r12_centers c ON dp.h3_res12 = c.h3_res12
),
candidates AS (
    SELECT * EXCLUDE (c12_pt), ROUND(ST_Distance(closest_pt_3812, c12_pt), 2)::DOUBLE AS dist_to_cell_center_m FROM cand_pts
),
true_int AS (
    SELECT DISTINCT c1.h3_res12, c1.segment_id, TRUE AS is_true_intersection
    FROM candidates c1 JOIN candidates c2 ON c1.h3_res12 = c2.h3_res12 AND c1.segment_id != c2.segment_id
    WHERE len(list_filter(c1.conn_ids, lambda x: x IS NOT NULL AND list_contains(c2.conn_ids, x))) > 0 OR ST_Distance(c1.closest_pt_3812, c2.closest_pt_3812) <= {true_intersection_max_dist_m}
)
SELECT c1.*, COALESCE(ti.is_true_intersection, FALSE)::BOOLEAN AS is_true_intersection FROM candidates c1 LEFT JOIN true_int ti ON c1.h3_res12 = ti.h3_res12 AND c1.segment_id = ti.segment_id;

CREATE OR REPLACE TABLE {out_road_topo_table} AS
SELECT h3_res12::BIGINT AS h3_res12, h3_res11::BIGINT AS h3_res11, h3_res9::BIGINT AS h3_res9, h3_res8::BIGINT AS h3_res8,
    segment_id::VARCHAR AS segment_id, road_class::VARCHAR AS road_class, road_subclass::VARCHAR AS road_subclass,
    class_prio::SMALLINT AS class_prio, flow_direction::VARCHAR AS flow_direction, max_speed_kmh::SMALLINT AS max_speed_kmh,
    is_cobblestone_seg::BOOLEAN AS is_cobblestone_seg, is_true_intersection::BOOLEAN AS is_true_intersection,
    street_fr::VARCHAR AS street_fr, street_nl::VARCHAR AS street_nl, street_norm_fr::VARCHAR AS street_norm_fr,
    street_norm_nl::VARCHAR AS street_norm_nl, dist_to_cell_center_m::DOUBLE AS dist_to_cell_center_m,
    ST_Multi(closest_pt_3812)::GEOMETRY('{metric_crs}') AS geometry
FROM tmp_road_topo ORDER BY h3_res12 ASC, class_prio ASC, segment_id ASC;

CREATE OR REPLACE TEMP TABLE tmp_road_magnets AS
WITH crossroad_meta AS (SELECT h3_res12, COUNT(DISTINCT segment_id)::SMALLINT AS crossroad_segments_cnt, BOOL_OR(is_true_intersection)::BOOLEAN AS cell_true_intersection FROM tmp_road_topo GROUP BY 1),
winners AS (SELECT * FROM tmp_road_topo QUALIFY row_number() OVER (PARTITION BY h3_res12 ORDER BY dist_to_cell_center_m ASC, class_prio ASC, segment_id ASC) = 1),
r11_centers AS (
    SELECT h3_res11, ST_Transform(ST_Point(h3_cell_to_lng_udf(h3_res11), h3_cell_to_lat_udf(h3_res11)), 'OGC:CRS84', '{metric_crs}', true) AS c11_pt
    FROM (SELECT DISTINCT h3_res11 FROM winners WHERE h3_res11 > 0)
),
r9_centers AS (
    SELECT h3_res9, ST_Transform(ST_Point(h3_cell_to_lng_udf(h3_res9), h3_cell_to_lat_udf(h3_res9)), 'OGC:CRS84', '{metric_crs}', true) AS c9_pt
    FROM (SELECT DISTINCT h3_res9 FROM winners WHERE h3_res9 > 0)
),
base_mag AS (
    SELECT printf('%x', w.h3_res12)::VARCHAR AS magnet_id, w.h3_res12, w.h3_res11, h3_to_parent_macro(w.h3_res12, 10)::BIGINT AS h3_res10, w.h3_res9, w.h3_res8,
        w.segment_id, cm.crossroad_segments_cnt, cm.cell_true_intersection AS is_true_intersection, w.road_class, w.road_subclass, w.class_prio, w.flow_direction, w.max_speed_kmh, w.is_cobblestone_seg,
        w.street_fr, w.street_nl, w.street_norm_fr, w.street_norm_nl, w.closest_pt_3812::GEOMETRY('{metric_crs}') AS pt_0d_3812,
        ST_Distance(w.closest_pt_3812, c11.c11_pt) AS d_c11, ST_Distance(w.closest_pt_3812, c9.c9_pt) AS d_c9
    FROM winners w JOIN crossroad_meta cm ON w.h3_res12 = cm.h3_res12 LEFT JOIN r11_centers c11 ON w.h3_res11 = c11.h3_res11 LEFT JOIN r9_centers c9 ON w.h3_res9 = c9.h3_res9
)
SELECT bm.*,
    FIRST_VALUE(bm.h3_res12) OVER (PARTITION BY bm.h3_res11 ORDER BY bm.d_c11 ASC, bm.class_prio ASC, bm.h3_res12 ASC)::BIGINT AS anchor_res11_h3_res12,
    FIRST_VALUE(bm.h3_res12) OVER (PARTITION BY bm.h3_res9 ORDER BY bm.class_prio ASC, bm.d_c9 ASC, bm.h3_res12 ASC)::BIGINT AS anchor_res9_h3_res12
FROM base_mag bm;
