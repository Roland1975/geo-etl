-- core/sql/super_magnet/03_divisions_pip.sql
-- VERSION ID: 01
-- [REG-SUPER-01] & [GLOBAL-ARC-49] Point-in-Polygon 0D division resolution and xxh64 hash key.

CREATE OR REPLACE TEMP TABLE tmp_point_divisions AS
WITH active_res9_pts AS (
    SELECT -h3_res9::BIGINT AS pt_key, h3_res9,
        ST_Transform(ST_Point(h3_cell_to_lng_udf(h3_res9), h3_cell_to_lat_udf(h3_res9)), 'OGC:CRS84', 'EPSG:3812', true) AS pt_0d_3812
    FROM (SELECT DISTINCT h3_res9 FROM tmp_road_magnets WHERE h3_res9 > 0)
),
all_pts AS (
    SELECT h3_res12 AS pt_key, h3_res9, pt_0d_3812 FROM tmp_road_magnets
    UNION ALL SELECT pt_key, h3_res9, pt_0d_3812 FROM active_res9_pts
),
bridge_counts AS (
    SELECT h3_cell, hierarchy_level, COUNT(*) AS cnt, FIRST(division_id) AS single_id,
        FIRST(COALESCE(name_fr, name)) AS single_fr, FIRST(COALESCE(name_nl, name)) AS single_nl
    FROM {div_bridge_expr} GROUP BY h3_cell, hierarchy_level
),
pip_resolved AS (
    SELECT p.pt_key, p.h3_res9, lvl.l AS hierarchy_level,
        COALESCE(CASE WHEN bc.cnt = 1 THEN bc.single_id END, c.division_id, bc.single_id) AS div_id,
        COALESCE(CASE WHEN bc.cnt = 1 THEN bc.single_fr END, c.name_fr, c.name, bc.single_fr) AS name_fr,
        COALESCE(CASE WHEN bc.cnt = 1 THEN bc.single_nl END, c.name_nl, c.name, bc.single_nl) AS name_nl
    FROM all_pts p CROSS JOIN (SELECT unnest([1, 2, 3, 4, 5]) AS l) lvl
    LEFT JOIN bridge_counts bc ON p.h3_res9 = bc.h3_cell AND lvl.l = bc.hierarchy_level
    LEFT JOIN tmp_div_contours_all c ON bc.cnt > 1 AND lvl.l = c.hierarchy_level AND ST_Contains(c.geometry, p.pt_0d_3812)
),
pivoted AS (
    SELECT pt_key,
        FIRST(div_id) FILTER (WHERE hierarchy_level = 1) AS l1_id, FIRST(name_fr) FILTER (WHERE hierarchy_level = 1) AS country_fr, FIRST(name_nl) FILTER (WHERE hierarchy_level = 1) AS country_nl,
        FIRST(div_id) FILTER (WHERE hierarchy_level = 2) AS l2_id, FIRST(name_fr) FILTER (WHERE hierarchy_level = 2) AS region_fr, FIRST(name_nl) FILTER (WHERE hierarchy_level = 2) AS region_nl,
        FIRST(div_id) FILTER (WHERE hierarchy_level = 3) AS l3_id, FIRST(name_fr) FILTER (WHERE hierarchy_level = 3) AS admin_fr, FIRST(name_nl) FILTER (WHERE hierarchy_level = 3) AS admin_nl,
        COALESCE(FIRST(div_id) FILTER (WHERE hierarchy_level = 4), FIRST(div_id) FILTER (WHERE hierarchy_level = 3)) AS l4_id,
        COALESCE(FIRST(name_fr) FILTER (WHERE hierarchy_level = 4), FIRST(name_fr) FILTER (WHERE hierarchy_level = 3)) AS locality_fr,
        COALESCE(FIRST(name_nl) FILTER (WHERE hierarchy_level = 4), FIRST(name_nl) FILTER (WHERE hierarchy_level = 3)) AS locality_nl,
        FIRST(div_id) FILTER (WHERE hierarchy_level = 5) AS l5_id, FIRST(name_fr) FILTER (WHERE hierarchy_level = 5) AS neighborhood_fr, FIRST(name_nl) FILTER (WHERE hierarchy_level = 5) AS neighborhood_nl
    FROM pip_resolved GROUP BY pt_key
)
SELECT *, xxh64_int64_udf(COALESCE(l1_id, '') || '|' || COALESCE(l2_id, '') || '|' || COALESCE(l3_id, '') || '|' || COALESCE(l4_id, '') || '|' || COALESCE(l5_id, ''))::BIGINT AS div_hash_id
FROM pivoted;
