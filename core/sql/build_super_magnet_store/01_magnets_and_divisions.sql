-- core/sql/build_super_magnet_store/01_magnets_and_divisions.sql
-- VERSION ID: 03
-- [REG-SUPER-01], [GLOBAL-ARC-10] & [GLOBAL-ARC-49] 1:1 H3 Res 12 road magnets, 0D xxh64 divisions & deduplicated highway targets.

CREATE OR REPLACE TEMP TABLE tmp_merged_roads AS
WITH raw_hab AS (SELECT {road_id_expr}::VARCHAR AS segment_id, COALESCE(CAST(misc.class AS VARCHAR), 'unclassified') AS road_class,
        COALESCE(NULLIF(TRIM(CAST(misc.subclass AS VARCHAR)), ''), COALESCE(CAST(misc.class AS VARCHAR), 'unclassified')) AS road_subclass,
        {st_fr_expr} AS street_fr, {st_nl_expr} AS street_nl, {speed_expr} AS seg_speed_kmh, {cobble_expr} AS is_cobble, geometry
    FROM {road_src_expr} WHERE geometry IS NOT NULL AND COALESCE(CAST(misc.class AS VARCHAR), 'unclassified') IN ({habitable_roads_in}) AND COALESCE(CAST(misc.subclass AS VARCHAR), '') NOT IN ('sidewalk', 'crosswalk')
), grouped AS (SELECT segment_id,
        FIRST(road_class ORDER BY CASE road_class WHEN 'primary' THEN 1 WHEN 'trunk' THEN 2 WHEN 'secondary' THEN 3 WHEN 'tertiary' THEN 4 WHEN 'residential' THEN 5 WHEN 'living_street' THEN 6 WHEN 'pedestrian' THEN 7 ELSE 8 END) AS road_class,
        FIRST(road_subclass) AS road_subclass, FIRST(street_fr) FILTER (WHERE street_fr IS NOT NULL) AS street_fr, FIRST(street_nl) FILTER (WHERE street_nl IS NOT NULL) AS street_nl,
        MAX(seg_speed_kmh)::SMALLINT AS raw_speed_kmh, BOOL_OR(COALESCE(is_cobble, FALSE)) AS is_cobblestone_seg, ST_Multi(ST_LineMerge(ST_Union_Agg(geometry)))::GEOMETRY('EPSG:3812') AS geometry
    FROM raw_hab GROUP BY segment_id
)
SELECT segment_id, road_class, road_subclass, street_fr, street_nl, norm_lex(street_fr) AS street_norm_fr, norm_lex(street_nl) AS street_norm_nl,
    CASE road_class WHEN 'primary' THEN 1 WHEN 'trunk' THEN 2 WHEN 'secondary' THEN 3 WHEN 'tertiary' THEN 4 WHEN 'residential' THEN 5 WHEN 'living_street' THEN 6 WHEN 'pedestrian' THEN 7 ELSE 8 END AS class_prio,
    COALESCE(raw_speed_kmh, {default_speed_case_sql})::SMALLINT AS max_speed_kmh, COALESCE(is_cobblestone_seg, FALSE)::BOOLEAN AS is_cobblestone_seg, geometry
FROM grouped WHERE geometry IS NOT NULL AND ST_IsEmpty(geometry) = FALSE;
CREATE OR REPLACE TEMP TABLE tmp_road_magnets AS
WITH dumped AS (SELECT segment_id, ST_GeomFromWKB(unnest(ST_DumpPoints_UDF(ST_Segmentize_UDF(ST_AsWKB(geometry), {road_densify_step_m})))) AS pt_3812 FROM tmp_merged_roads),
distinct_pairs AS (SELECT DISTINCT h3_latlng_to_cell_udf(ST_Y(ST_Transform(pt_3812, 'EPSG:3812', 'OGC:CRS84', true)), ST_X(ST_Transform(pt_3812, 'EPSG:3812', 'OGC:CRS84', true)), 12)::BIGINT AS h3_res12, segment_id FROM dumped WHERE pt_3812 IS NOT NULL),
candidates AS (
    SELECT dp.h3_res12, r.*, ST_ClosestPoint(r.geometry, ST_Transform(ST_Point(h3_cell_to_lng_udf(dp.h3_res12), h3_cell_to_lat_udf(dp.h3_res12)), 'OGC:CRS84', 'EPSG:3812', true)) AS closest_pt_3812,
        ROUND(ST_Distance(r.geometry, ST_Transform(ST_Point(h3_cell_to_lng_udf(dp.h3_res12), h3_cell_to_lat_udf(dp.h3_res12)), 'OGC:CRS84', 'EPSG:3812', true)), 2) AS dist_to_cell_center_m
    FROM distinct_pairs dp JOIN tmp_merged_roads r ON dp.segment_id = r.segment_id WHERE dp.h3_res12 > 0
), crossroad_meta AS (SELECT h3_res12, COUNT(DISTINCT segment_id)::SMALLINT AS crossroad_segments_cnt,
        list_distinct(list_filter(list(street_norm_fr), lambda x: x IS NOT NULL AND x != '')) AS all_norms_fr, list_distinct(list_filter(list(street_norm_nl), lambda x: x IS NOT NULL AND x != '')) AS all_norms_nl
    FROM candidates GROUP BY 1
),
winners AS (SELECT * FROM candidates QUALIFY row_number() OVER (PARTITION BY h3_res12 ORDER BY dist_to_cell_center_m ASC, class_prio ASC, segment_id ASC) = 1),
base_mag AS (
    SELECT printf('%x', w.h3_res12)::VARCHAR AS magnet_id, w.h3_res12, h3_to_parent_macro(w.h3_res12, 11)::BIGINT AS h3_res11, h3_to_parent_macro(w.h3_res12, 10)::BIGINT AS h3_res10,
        h3_to_parent_macro(w.h3_res12, 9)::BIGINT AS h3_res9, h3_to_parent_macro(w.h3_res12, 8)::BIGINT AS h3_res8, w.segment_id, cm.crossroad_segments_cnt, w.road_class, w.road_subclass, w.class_prio,
        w.max_speed_kmh, w.is_cobblestone_seg, w.street_fr, w.street_nl, w.street_norm_fr, w.street_norm_nl, cm.all_norms_fr, cm.all_norms_nl, w.closest_pt_3812::GEOMETRY('EPSG:3812') AS pt_0d_3812,
        ST_X(w.closest_pt_3812) AS x_3812, ST_Y(w.closest_pt_3812) AS y_3812,
        ST_Distance(w.closest_pt_3812, ST_Transform(ST_Point(h3_cell_to_lng_udf(h3_to_parent_macro(w.h3_res12, 11)), h3_cell_to_lat_udf(h3_to_parent_macro(w.h3_res12, 11))), 'OGC:CRS84', 'EPSG:3812', true)) AS d_c11,
        ST_Distance(w.closest_pt_3812, ST_Transform(ST_Point(h3_cell_to_lng_udf(h3_to_parent_macro(w.h3_res12, 9)), h3_cell_to_lat_udf(h3_to_parent_macro(w.h3_res12, 9))), 'OGC:CRS84', 'EPSG:3812', true)) AS d_c9
    FROM winners w JOIN crossroad_meta cm ON w.h3_res12 = cm.h3_res12
)
SELECT bm.*, FIRST_VALUE(bm.h3_res12) OVER (PARTITION BY bm.h3_res11 ORDER BY bm.d_c11 ASC, bm.class_prio ASC, bm.h3_res12 ASC)::BIGINT AS anchor_res11_h3_res12,
    FIRST_VALUE(bm.h3_res12) OVER (PARTITION BY bm.h3_res9 ORDER BY bm.class_prio ASC, bm.d_c9 ASC, bm.h3_res12 ASC)::BIGINT AS anchor_res9_h3_res12
FROM base_mag bm;
CREATE OR REPLACE TEMP TABLE tmp_point_divisions AS
WITH all_pts AS (
    SELECT h3_res12 AS pt_key, h3_res9, pt_0d_3812 FROM tmp_road_magnets
    UNION ALL SELECT -h3_res9::BIGINT AS pt_key, h3_res9, ST_Transform(ST_Point(h3_cell_to_lng_udf(h3_res9), h3_cell_to_lat_udf(h3_res9)), 'OGC:CRS84', 'EPSG:3812', true) FROM (SELECT DISTINCT h3_res9 FROM tmp_road_magnets WHERE h3_res9 > 0)
),
bridge_counts AS (SELECT h3_cell, hierarchy_level, COUNT(*) AS cnt, FIRST(division_id) AS single_id, FIRST(COALESCE(name_fr, name)) AS single_fr, FIRST(COALESCE(name_nl, name)) AS single_nl FROM {div_bridge_expr} GROUP BY h3_cell, hierarchy_level),
pip_resolved AS (
    SELECT p.pt_key, lvl.l AS hierarchy_level, COALESCE(CASE WHEN bc.cnt = 1 THEN bc.single_id END, c.division_id, bc.single_id) AS div_id,
        COALESCE(CASE WHEN bc.cnt = 1 THEN bc.single_fr END, c.name_fr, c.name, bc.single_fr) AS name_fr, COALESCE(CASE WHEN bc.cnt = 1 THEN bc.single_nl END, c.name_nl, c.name, bc.single_nl) AS name_nl
    FROM all_pts p CROSS JOIN (SELECT unnest([1, 2, 3, 4, 5]) AS l) lvl LEFT JOIN bridge_counts bc ON p.h3_res9 = bc.h3_cell AND lvl.l = bc.hierarchy_level
    LEFT JOIN tmp_div_contours_all c ON bc.cnt > 1 AND lvl.l = c.hierarchy_level AND ST_Contains(c.geometry, p.pt_0d_3812)
),
pivoted AS (
    SELECT pt_key, FIRST(div_id) FILTER (WHERE hierarchy_level = 1) AS l1_id, FIRST(name_fr) FILTER (WHERE hierarchy_level = 1) AS country_fr, FIRST(name_nl) FILTER (WHERE hierarchy_level = 1) AS country_nl,
        FIRST(div_id) FILTER (WHERE hierarchy_level = 2) AS l2_id, FIRST(name_fr) FILTER (WHERE hierarchy_level = 2) AS region_fr, FIRST(name_nl) FILTER (WHERE hierarchy_level = 2) AS region_nl,
        FIRST(div_id) FILTER (WHERE hierarchy_level = 3) AS l3_id, FIRST(name_fr) FILTER (WHERE hierarchy_level = 3) AS admin_fr, FIRST(name_nl) FILTER (WHERE hierarchy_level = 3) AS admin_nl,
        COALESCE(FIRST(div_id) FILTER (WHERE hierarchy_level = 4), FIRST(div_id) FILTER (WHERE hierarchy_level = 3)) AS l4_id,
        COALESCE(FIRST(name_fr) FILTER (WHERE hierarchy_level = 4), FIRST(name_fr) FILTER (WHERE hierarchy_level = 3)) AS locality_fr,
        COALESCE(FIRST(name_nl) FILTER (WHERE hierarchy_level = 4), FIRST(name_nl) FILTER (WHERE hierarchy_level = 3)) AS locality_nl,
        FIRST(div_id) FILTER (WHERE hierarchy_level = 5) AS l5_id, FIRST(name_fr) FILTER (WHERE hierarchy_level = 5) AS neighborhood_fr, FIRST(name_nl) FILTER (WHERE hierarchy_level = 5) AS neighborhood_nl
    FROM pip_resolved GROUP BY pt_key
)
SELECT *, xxh64_int64_udf(COALESCE(l1_id, '') || '|' || COALESCE(l2_id, '') || '|' || COALESCE(l3_id, '') || '|' || COALESCE(l4_id, '') || '|' || COALESCE(l5_id, ''))::BIGINT AS div_hash_id FROM pivoted;
CREATE OR REPLACE TABLE {out_highway_targets_table} AS
WITH active_r8 AS (SELECT DISTINCT unnest(h3_grid_disk_udf(h3_res8, 1))::BIGINT AS r8 FROM tmp_road_magnets WHERE h3_res8 > 0),
raw_hw AS (
    SELECT {hw_id_expr}::VARCHAR AS entity_id, CAST(misc.class AS VARCHAR) AS r_cls, COALESCE(CAST(misc.subclass AS VARCHAR), '') AS r_sub,
        ST_Centroid(geometry) AS pt_3812, ST_Transform(ST_Centroid(geometry), 'EPSG:3812', 'OGC:CRS84', true) AS pt_wgs84
    FROM {hw_road_expr} WHERE geometry IS NOT NULL AND CAST(misc.class AS VARCHAR) IN ('motorway', 'trunk', 'primary', 'secondary')
      AND (COALESCE(h3_cell, 0) = 0 OR h3_to_parent_macro(h3_cell, 8) IN (SELECT r8 FROM active_r8))
),
indexed_hw AS (
    SELECT h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), 12)::BIGINT AS target_res12,
        CASE WHEN r_cls IN ('motorway', 'trunk') AND (r_sub = 'link' OR r_cls IN ('motorway_link', 'trunk_link')) THEN 'highway_motorway_onramp'
             WHEN r_cls IN ('motorway', 'trunk') THEN 'highway_motorway_axis' WHEN r_cls = 'primary' THEN 'highway_primary_road' ELSE 'highway_secondary_road' END AS target_slug,
        entity_id, ST_X(pt_3812)::DOUBLE AS x_3812, ST_Y(pt_3812)::DOUBLE AS y_3812, ST_X(pt_wgs84)::DOUBLE AS lon, ST_Y(pt_wgs84)::DOUBLE AS lat
    FROM raw_hw
)
SELECT FIRST(target_res12 ORDER BY target_res12 ASC)::BIGINT AS target_res12, h3_to_parent_macro(target_res12, 9)::BIGINT AS target_res9,
    FIRST(h3_to_parent_macro(target_res12, 8) ORDER BY target_res12 ASC)::BIGINT AS target_res8, target_slug, FIRST(entity_id ORDER BY target_res12 ASC) AS entity_id,
    AVG(x_3812)::DOUBLE AS x_3812, AVG(y_3812)::DOUBLE AS y_3812, AVG(lon)::DOUBLE AS lon, AVG(lat)::DOUBLE AS lat
FROM indexed_hw WHERE target_res12 > 0 GROUP BY h3_to_parent_macro(target_res12, 9), target_slug ORDER BY target_slug, target_res12;
