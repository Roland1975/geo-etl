-- core/sql/build_road_magnets_res12/02_divisions_and_hw_targets.sql
-- [REG-SUPER-01], [REG-DL-02], [GLOBAL-ARC-10] & [GLOBAL-ARC-50] Partitioned BBOX L1..L4/L5 0D Point-in-Polygon divisions, road_magnets_res12 & Res 11 highway targets.

CREATE OR REPLACE TABLE {out_highway_targets_table} AS
WITH active_r8 AS (SELECT DISTINCT unnest(h3_grid_disk_udf(h3_res8, 1))::BIGINT AS r8 FROM tmp_road_magnets WHERE h3_res8 > 0),
raw_hw_seg AS (
    SELECT {hw_id_expr}::VARCHAR AS entity_id,
        CASE WHEN LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) IN (SELECT LOWER(TRIM(road_class)) FROM tmp_cfg_road_magnets WHERE LOWER(TRIM(enabled)) = 'true' AND TRIM(highway_entry_rule_enum) = 'AXIS_SAMPLE_RES11') AND LOWER(COALESCE(CAST(misc.subclass AS VARCHAR), '')) = 'link'
             THEN LOWER(CAST(misc.class AS VARCHAR)) || '_link' ELSE LOWER(COALESCE(CAST(misc.class AS VARCHAR), 'unclassified')) END AS eff_road_class,
        ST_Centroid(geometry) AS pt_3812, ST_Transform(ST_Centroid(geometry), '{metric_crs}', 'OGC:CRS84', true) AS pt_wgs84
    FROM {hw_road_expr} WHERE geometry IS NOT NULL AND (COALESCE(h3_cell, 0) = 0 OR h3_to_parent_macro(h3_cell, 8) IN (SELECT r8 FROM active_r8))
),
cand_hw AS (
    SELECT h3_latlng_to_cell_udf(ST_Y(s.pt_wgs84), ST_X(s.pt_wgs84), 12)::BIGINT AS target_res12, TRIM(cfg.highway_target_slug)::VARCHAR AS target_slug, s.entity_id,
        FALSE AS is_true_intersection, 1::SMALLINT AS crossroad_segments_cnt, s.pt_3812, s.pt_wgs84
    FROM raw_hw_seg s JOIN tmp_cfg_road_magnets cfg ON s.eff_road_class = LOWER(TRIM(cfg.road_class))
    WHERE LOWER(TRIM(cfg.enabled)) = 'true' AND TRIM(cfg.highway_target_slug) != 'NONE' AND TRIM(cfg.highway_entry_rule_enum) IN ('ONRAMP_LINK_CENTROID', 'AXIS_SAMPLE_RES11')
    UNION ALL
    SELECT t.h3_res12 AS target_res12, TRIM(cfg.highway_target_slug)::VARCHAR AS target_slug, t.segment_id AS entity_id, t.is_true_intersection, COALESCE(m.crossroad_segments_cnt, 1)::SMALLINT AS crossroad_segments_cnt,
        t.closest_pt_3812 AS pt_3812, ST_Transform(t.closest_pt_3812, '{metric_crs}', 'OGC:CRS84', true) AS pt_wgs84
    FROM tmp_road_topo t JOIN tmp_cfg_road_magnets cfg ON t.road_class = LOWER(TRIM(cfg.road_class)) LEFT JOIN tmp_road_magnets m ON t.h3_res12 = m.h3_res12
    WHERE LOWER(TRIM(cfg.enabled)) = 'true' AND TRIM(cfg.highway_target_slug) != 'NONE' AND TRIM(cfg.highway_entry_rule_enum) = 'INTERSECTION_NODE_RES11'
)
SELECT FIRST(target_res12 ORDER BY is_true_intersection DESC, crossroad_segments_cnt DESC, target_res12 ASC, entity_id ASC)::BIGINT AS target_res12,
    FIRST(h3_to_parent_macro(target_res12, 9) ORDER BY is_true_intersection DESC, crossroad_segments_cnt DESC, target_res12 ASC, entity_id ASC)::BIGINT AS target_res9,
    FIRST(h3_to_parent_macro(target_res12, 8) ORDER BY is_true_intersection DESC, crossroad_segments_cnt DESC, target_res12 ASC, entity_id ASC)::BIGINT AS target_res8,
    target_slug::VARCHAR AS target_slug, FIRST(entity_id ORDER BY is_true_intersection DESC, crossroad_segments_cnt DESC, target_res12 ASC, entity_id ASC)::VARCHAR AS entity_id,
    FIRST(ST_X(pt_3812) ORDER BY is_true_intersection DESC, crossroad_segments_cnt DESC, target_res12 ASC, entity_id ASC)::DOUBLE AS x_3812, FIRST(ST_Y(pt_3812) ORDER BY is_true_intersection DESC, crossroad_segments_cnt DESC, target_res12 ASC, entity_id ASC)::DOUBLE AS y_3812,
    FIRST(ST_X(pt_wgs84) ORDER BY is_true_intersection DESC, crossroad_segments_cnt DESC, target_res12 ASC, entity_id ASC)::DOUBLE AS lon, FIRST(ST_Y(pt_wgs84) ORDER BY is_true_intersection DESC, crossroad_segments_cnt DESC, target_res12 ASC, entity_id ASC)::DOUBLE AS lat
FROM cand_hw WHERE target_res12 > 0 GROUP BY h3_to_parent_macro(target_res12, 11), target_slug ORDER BY target_slug, target_res12;
DROP TABLE IF EXISTS tmp_road_topo;

CREATE OR REPLACE TEMP TABLE tmp_point_divisions AS
WITH all_pts_raw AS (
    SELECT h3_res12 AS pt_key, h3_res9, pt_0d_3812 FROM tmp_road_magnets
    UNION ALL SELECT -h3_res9::BIGINT AS pt_key, h3_res9, ST_Transform(ST_Point(h3_cell_to_lng_udf(h3_res9), h3_cell_to_lat_udf(h3_res9)), 'OGC:CRS84', '{metric_crs}', true)
    FROM (SELECT DISTINCT h3_res9 FROM tmp_road_magnets WHERE h3_res9 > 0)
), all_pts AS MATERIALIZED (
    SELECT pt_key, h3_res9, pt_0d_3812, ST_X(pt_0d_3812) AS px, ST_Y(pt_0d_3812) AS py, CAST(FLOOR(ST_X(pt_0d_3812) / 500.0) AS BIGINT) AS gx, CAST(FLOOR(ST_Y(pt_0d_3812) / 500.0) AS BIGINT) AS gy FROM all_pts_raw
), bridge_counts AS MATERIALIZED (
    SELECT h3_cell, hierarchy_level, COUNT(*) AS cnt, FIRST(division_id ORDER BY division_id ASC) AS single_id, FIRST(country_iso2 ORDER BY division_id ASC) AS single_iso, FIRST(region_scope ORDER BY division_id ASC) AS single_reg, FIRST(language_zone ORDER BY division_id ASC) AS single_lz, FIRST(COALESCE(name_fr, name) ORDER BY division_id ASC) AS single_fr, FIRST(COALESCE(name_nl, name) ORDER BY division_id ASC) AS single_nl, FIRST(name_de ORDER BY division_id ASC) AS single_de, FIRST(name_lb ORDER BY division_id ASC) AS single_lb, FIRST(COALESCE(name_local, name) ORDER BY division_id ASC) AS single_loc
    FROM {div_bridge_expr} GROUP BY h3_cell, hierarchy_level
), contours_env AS MATERIALIZED (
    SELECT hierarchy_level, division_id, country_iso2, region_scope, language_zone, name, name_fr, name_nl, name_de, name_lb, name_local, geometry, ST_XMin(geometry) AS xmin, ST_XMax(geometry) AS xmax, ST_YMin(geometry) AS ymin, ST_YMax(geometry) AS ymax
    FROM tmp_div_contours_all WHERE geometry IS NOT NULL
), b_pairs AS MATERIALIZED (
    SELECT p.pt_key, p.pt_0d_3812, p.gx, p.gy, b.hierarchy_level, c.division_id, c.country_iso2, c.region_scope, c.language_zone, COALESCE(c.name_fr, c.name) AS name_fr, COALESCE(c.name_nl, c.name) AS name_nl, c.name_de, c.name_lb, COALESCE(c.name_local, c.name) AS name_local
    FROM all_pts p JOIN bridge_counts bc ON p.h3_res9 = bc.h3_cell AND bc.hierarchy_level IN (1, 2, 3, 4) AND bc.cnt > 1
    JOIN {div_bridge_expr} b ON b.h3_cell = p.h3_res9 AND b.hierarchy_level = bc.hierarchy_level
    JOIN contours_env c ON c.hierarchy_level = b.hierarchy_level AND c.division_id = b.division_id AND p.px BETWEEN c.xmin AND c.xmax AND p.py BETWEEN c.ymin AND c.ymax
), touched_tiles AS (SELECT DISTINCT hierarchy_level, division_id, gx, gy FROM b_pairs),
clipped_tiles AS MATERIALIZED (
    SELECT t.hierarchy_level, t.division_id, t.gx, t.gy, ST_Intersection(c.geometry, ST_MakeEnvelope(t.gx * 500.0 - 1.0, t.gy * 500.0 - 1.0, (t.gx + 1) * 500.0 + 1.0, (t.gy + 1) * 500.0 + 1.0)) AS tile_geom
    FROM touched_tiles t JOIN contours_env c ON c.hierarchy_level = t.hierarchy_level AND c.division_id = t.division_id
    WHERE ST_Intersects(c.geometry, ST_MakeEnvelope(t.gx * 500.0 - 1.0, t.gy * 500.0 - 1.0, (t.gx + 1) * 500.0 + 1.0, (t.gy + 1) * 500.0 + 1.0))
), border_cands AS (
    SELECT bp.pt_key, bp.hierarchy_level, bp.division_id, bp.country_iso2, bp.region_scope, bp.language_zone, bp.name_fr, bp.name_nl, bp.name_de, bp.name_lb, bp.name_local FROM b_pairs bp
    JOIN clipped_tiles ct ON bp.hierarchy_level = ct.hierarchy_level AND bp.division_id = ct.division_id AND bp.gx = ct.gx AND bp.gy = ct.gy WHERE ST_Contains(ct.tile_geom, bp.pt_0d_3812)
), l5_x AS (SELECT division_id, ymin, ymax, unnest(range(CAST(FLOOR(xmin / 500.0) AS BIGINT), CAST(FLOOR(xmax / 500.0) AS BIGINT) + 1)) AS gx FROM contours_env WHERE hierarchy_level = 5),
l5_raw AS (SELECT division_id, gx, unnest(range(CAST(FLOOR(ymin / 500.0) AS BIGINT), CAST(FLOOR(ymax / 500.0) AS BIGINT) + 1)) AS gy FROM l5_x),
l5_grid AS MATERIALIZED (
    SELECT g.division_id, g.gx, g.gy, ST_Contains(c.geometry, ST_MakeEnvelope(g.gx * 500.0, g.gy * 500.0, (g.gx + 1) * 500.0, (g.gy + 1) * 500.0)) AS is_full
    FROM l5_raw g JOIN contours_env c ON c.hierarchy_level = 5 AND c.division_id = g.division_id
    WHERE ST_Intersects(c.geometry, ST_MakeEnvelope(g.gx * 500.0, g.gy * 500.0, (g.gx + 1) * 500.0, (g.gy + 1) * 500.0))
), pip_resolved AS (
    SELECT p.pt_key, bc.hierarchy_level, bc.single_id AS div_id, bc.single_iso AS country_iso2, bc.single_reg AS region_scope, bc.single_lz AS language_zone, bc.single_fr AS name_fr, bc.single_nl AS name_nl, bc.single_de AS name_de, bc.single_lb AS name_lb, bc.single_loc AS name_local FROM all_pts p JOIN bridge_counts bc ON p.h3_res9 = bc.h3_cell AND bc.hierarchy_level IN (1, 2, 3, 4) AND bc.cnt = 1
    UNION ALL
    SELECT p.pt_key, bc.hierarchy_level, COALESCE(m.division_id, bc.single_id) AS div_id, COALESCE(m.country_iso2, bc.single_iso) AS country_iso2, COALESCE(m.region_scope, bc.single_reg) AS region_scope, COALESCE(m.language_zone, bc.single_lz) AS language_zone, COALESCE(m.name_fr, bc.single_fr) AS name_fr, COALESCE(m.name_nl, bc.single_nl) AS name_nl, COALESCE(m.name_de, bc.single_de) AS name_de, COALESCE(m.name_lb, bc.single_lb) AS name_lb, COALESCE(m.name_local, bc.single_loc) AS name_local FROM all_pts p JOIN bridge_counts bc ON p.h3_res9 = bc.h3_cell AND bc.hierarchy_level IN (1, 2, 3, 4) AND bc.cnt > 1 LEFT JOIN border_cands m ON m.pt_key = p.pt_key AND m.hierarchy_level = bc.hierarchy_level
    UNION ALL
    SELECT p.pt_key, 5 AS hierarchy_level, c.division_id AS div_id, c.country_iso2, c.region_scope, c.language_zone, COALESCE(c.name_fr, c.name) AS name_fr, COALESCE(c.name_nl, c.name) AS name_nl, c.name_de, c.name_lb, COALESCE(c.name_local, c.name) AS name_local FROM all_pts p JOIN l5_grid g ON p.gx = g.gx AND p.gy = g.gy JOIN contours_env c ON c.hierarchy_level = 5 AND c.division_id = g.division_id AND (g.is_full OR (p.px BETWEEN c.xmin AND c.xmax AND p.py BETWEEN c.ymin AND c.ymax AND ST_Contains(c.geometry, p.pt_0d_3812)))
    UNION ALL
    SELECT pt_key, 0 AS hierarchy_level, NULL::VARCHAR AS div_id, NULL::VARCHAR AS country_iso2, NULL::VARCHAR AS region_scope, NULL::VARCHAR AS language_zone, NULL::VARCHAR AS name_fr, NULL::VARCHAR AS name_nl, NULL::VARCHAR AS name_de, NULL::VARCHAR AS name_lb, NULL::VARCHAR AS name_local FROM all_pts
), pivoted AS (
    SELECT pt_key,
        FIRST(div_id ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 1) AS l1_id, FIRST(name_fr ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 1) AS country_fr, FIRST(name_nl ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 1) AS country_nl, FIRST(name_de ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 1) AS country_de, FIRST(name_lb ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 1) AS country_lb, FIRST(name_local ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 1) AS country_local,
        FIRST(div_id ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 2) AS l2_id, FIRST(name_fr ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 2) AS region_fr, FIRST(name_nl ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 2) AS region_nl, FIRST(name_de ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 2) AS region_de, FIRST(name_lb ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 2) AS region_lb, FIRST(name_local ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 2) AS region_local,
        FIRST(div_id ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 3) AS l3_id, FIRST(name_fr ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 3) AS admin_fr, FIRST(name_nl ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 3) AS admin_nl, FIRST(name_de ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 3) AS admin_de, FIRST(name_lb ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 3) AS admin_lb, FIRST(name_local ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 3) AS admin_local,
        COALESCE(FIRST(div_id ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 4), FIRST(div_id ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 3)) AS l4_id, COALESCE(FIRST(name_fr ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 4), FIRST(name_fr ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 3)) AS locality_fr, COALESCE(FIRST(name_nl ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 4), FIRST(name_nl ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 3)) AS locality_nl, COALESCE(FIRST(name_de ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 4), FIRST(name_de ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 3)) AS locality_de, COALESCE(FIRST(name_lb ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 4), FIRST(name_lb ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 3)) AS locality_lb, COALESCE(FIRST(name_local ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 4), FIRST(name_local ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 3)) AS locality_local,
        FIRST(div_id ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 5) AS l5_id, FIRST(name_fr ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 5) AS neighborhood_fr, FIRST(name_nl ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 5) AS neighborhood_nl, FIRST(name_de ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 5) AS neighborhood_de, FIRST(name_lb ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 5) AS neighborhood_lb, FIRST(name_local ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 5) AS neighborhood_local,
        COALESCE(FIRST(country_iso2 ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 4), FIRST(country_iso2 ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 5), FIRST(country_iso2 ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 3), FIRST(country_iso2 ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 2), FIRST(country_iso2 ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 1)) AS country_iso2, COALESCE(FIRST(region_scope ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 4), FIRST(region_scope ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 5), FIRST(region_scope ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 3), FIRST(region_scope ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 2)) AS region_scope, COALESCE(FIRST(language_zone ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 5), FIRST(language_zone ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 4), FIRST(language_zone ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 3), FIRST(language_zone ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 2)) AS language_zone,
        COALESCE(FIRST(name_de ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 5), FIRST(name_de ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 4), FIRST(name_de ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 3), FIRST(name_de ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 2), FIRST(name_de ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 1)) AS name_de, COALESCE(FIRST(name_lb ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 5), FIRST(name_lb ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 4), FIRST(name_lb ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 3), FIRST(name_lb ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 2), FIRST(name_lb ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 1)) AS name_lb, COALESCE(FIRST(name_local ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 5), FIRST(name_local ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 4), FIRST(name_local ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 3), FIRST(name_local ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 2), FIRST(name_local ORDER BY div_id ASC) FILTER (WHERE hierarchy_level = 1)) AS name_local
    FROM pip_resolved GROUP BY pt_key
)
SELECT *, xxh64_int64_udf(COALESCE(l1_id, '') || '|' || COALESCE(l2_id, '') || '|' || COALESCE(l3_id, '') || '|' || COALESCE(l4_id, '') || '|' || COALESCE(l5_id, ''))::BIGINT AS div_hash_id FROM pivoted;

CREATE OR REPLACE TABLE {out_div_lookup_table} AS
SELECT div_hash_id::BIGINT AS div_hash_id, FIRST(l1_id)::VARCHAR AS l1_id, FIRST(country_fr)::VARCHAR AS country_fr, FIRST(country_nl)::VARCHAR AS country_nl, FIRST(country_de)::VARCHAR AS country_de, FIRST(country_lb)::VARCHAR AS country_lb, FIRST(country_local)::VARCHAR AS country_local, FIRST(l2_id)::VARCHAR AS l2_id, FIRST(region_fr)::VARCHAR AS region_fr, FIRST(region_nl)::VARCHAR AS region_nl, FIRST(region_de)::VARCHAR AS region_de, FIRST(region_lb)::VARCHAR AS region_lb, FIRST(region_local)::VARCHAR AS region_local,
    FIRST(l3_id)::VARCHAR AS l3_id, FIRST(admin_fr)::VARCHAR AS admin_fr, FIRST(admin_nl)::VARCHAR AS admin_nl, FIRST(admin_de)::VARCHAR AS admin_de, FIRST(admin_lb)::VARCHAR AS admin_lb, FIRST(admin_local)::VARCHAR AS admin_local, FIRST(l4_id)::VARCHAR AS l4_id, FIRST(locality_fr)::VARCHAR AS locality_fr, FIRST(locality_nl)::VARCHAR AS locality_nl, FIRST(locality_de)::VARCHAR AS locality_de, FIRST(locality_lb)::VARCHAR AS locality_lb, FIRST(locality_local)::VARCHAR AS locality_local,
    FIRST(l5_id)::VARCHAR AS l5_id, FIRST(neighborhood_fr)::VARCHAR AS neighborhood_fr, FIRST(neighborhood_nl)::VARCHAR AS neighborhood_nl, FIRST(neighborhood_de)::VARCHAR AS neighborhood_de, FIRST(neighborhood_lb)::VARCHAR AS neighborhood_lb, FIRST(neighborhood_local)::VARCHAR AS neighborhood_local, FIRST(country_iso2)::VARCHAR AS country_iso2, FIRST(region_scope)::VARCHAR AS region_scope, FIRST(language_zone)::VARCHAR AS language_zone, FIRST(name_de)::VARCHAR AS name_de, FIRST(name_lb)::VARCHAR AS name_lb, FIRST(name_local)::VARCHAR AS name_local, COUNT(*)::INTEGER AS magnets_and_cells_cnt
FROM tmp_point_divisions WHERE div_hash_id IS NOT NULL GROUP BY div_hash_id ORDER BY div_hash_id;

CREATE OR REPLACE TABLE {out_road_magnets_table} AS
SELECT m.magnet_id::VARCHAR AS magnet_id, m.h3_res12::BIGINT AS h3_res12, m.h3_res11::BIGINT AS h3_res11, m.h3_res10::BIGINT AS h3_res10, m.h3_res9::BIGINT AS h3_res9, m.h3_res8::BIGINT AS h3_res8,
    m.anchor_res11_h3_res12::BIGINT AS anchor_res11_h3_res12, m.anchor_res9_h3_res12::BIGINT AS anchor_res9_h3_res12, COALESCE(pd.div_hash_id, pd9.div_hash_id, 0)::BIGINT AS div_hash_id,
    m.segment_id::VARCHAR AS segment_id, m.crossroad_segments_cnt::SMALLINT AS crossroad_segments_cnt, m.is_true_intersection::BOOLEAN AS is_true_intersection, m.road_class::VARCHAR AS road_class,
    m.road_subclass::VARCHAR AS road_subclass, m.flow_direction::VARCHAR AS flow_direction, m.max_speed_kmh::SMALLINT AS max_speed_kmh, m.is_cobblestone_seg::BOOLEAN AS is_cobblestone_seg,
    m.street_fr::VARCHAR AS street_fr, m.street_nl::VARCHAR AS street_nl, m.street_norm_fr::VARCHAR AS street_norm_fr, m.street_norm_nl::VARCHAR AS street_norm_nl,
    ST_Multi(m.pt_0d_3812)::GEOMETRY('{metric_crs}') AS geometry
FROM tmp_road_magnets m LEFT JOIN tmp_point_divisions pd ON m.h3_res12 = pd.pt_key LEFT JOIN tmp_point_divisions pd9 ON -m.h3_res9 = pd9.pt_key;
