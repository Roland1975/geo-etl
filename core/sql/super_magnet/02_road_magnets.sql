-- core/sql/super_magnet/02_road_magnets.sql
-- VERSION ID: 01
-- [REG-SUPER-01], [GLOBAL-ARC-10] & [GLOBAL-ARC-49] Builds 1:1 H3 Res 12 road magnets and 0D points.

CREATE OR REPLACE TEMP TABLE tmp_road_magnets AS
WITH densified AS (
    SELECT segment_id, road_class, road_subclass, max_speed_kmh, is_cobblestone_seg,
        street_fr, street_nl, street_norm_fr, street_norm_nl,
        ST_GeomFromWKB(unnest(ST_DumpPoints_UDF(ST_Segmentize_UDF(ST_AsWKB(geometry), {road_densify_step_m})))) AS pt_3812
    FROM tmp_merged_roads
),
h3_indexed AS (
    SELECT *, h3_latlng_to_cell_udf(ST_Y(ST_Transform(pt_3812, 'EPSG:3812', 'OGC:CRS84', true)),
        ST_X(ST_Transform(pt_3812, 'EPSG:3812', 'OGC:CRS84', true)), 12)::BIGINT AS h3_res12
    FROM densified WHERE pt_3812 IS NOT NULL
),
with_center AS (
    SELECT *, ST_Transform(ST_Point(h3_cell_to_lng_udf(h3_res12), h3_cell_to_lat_udf(h3_res12)), 'OGC:CRS84', 'EPSG:3812', true) AS c12_pt,
        COUNT(DISTINCT segment_id) OVER (PARTITION BY h3_res12)::SMALLINT AS crossroad_segments_cnt
    FROM h3_indexed WHERE h3_res12 IS NOT NULL AND h3_res12 > 0
),
dedup_res12 AS (
    SELECT printf('%x', h3_res12)::VARCHAR AS magnet_id, h3_res12,
        h3_to_parent_macro(h3_res12, 11)::BIGINT AS h3_res11, h3_to_parent_macro(h3_res12, 10)::BIGINT AS h3_res10,
        h3_to_parent_macro(h3_res12, 9)::BIGINT AS h3_res9, h3_to_parent_macro(h3_res12, 8)::BIGINT AS h3_res8,
        segment_id, crossroad_segments_cnt, road_class, road_subclass, max_speed_kmh, is_cobblestone_seg,
        street_fr, street_nl, street_norm_fr, street_norm_nl,
        pt_3812::GEOMETRY('EPSG:3812') AS pt_0d_3812, ST_X(pt_3812) AS x_3812, ST_Y(pt_3812) AS y_3812
    FROM with_center
    QUALIFY row_number() OVER (PARTITION BY h3_res12 ORDER BY CASE WHEN street_fr IS NOT NULL OR street_nl IS NOT NULL THEN 0 ELSE 1 END ASC,
        CASE road_class WHEN 'primary' THEN 1 WHEN 'trunk' THEN 2 WHEN 'secondary' THEN 3 WHEN 'tertiary' THEN 4
            WHEN 'residential' THEN 5 WHEN 'living_street' THEN 6 WHEN 'pedestrian' THEN 7 ELSE 8 END ASC,
        ST_Distance(pt_3812, c12_pt) ASC, segment_id ASC) = 1
)
SELECT m.*, COALESCE(o9.origin_h3_cell, m.h3_res9)::BIGINT AS iso_origin_res9, COALESCE(o8.origin_h3_cell, m.h3_res8)::BIGINT AS iso_origin_res8
FROM dedup_res12 m
LEFT JOIN {orig_res9_expr} o9 ON m.h3_res9 = o9.origin_h3_cell
LEFT JOIN {orig_res8_expr} o8 ON m.h3_res8 = o8.origin_h3_cell;
