-- core/sql/super_magnet/01_merged_roads.sql
-- VERSION ID: 01
-- [REG-SUPER-01] & [GLOBAL-ARC-10] Merges habitable road segments in EPSG:3812 with speed and surface attributes.

CREATE OR REPLACE TEMP TABLE tmp_merged_roads AS
WITH raw_hab AS (
    SELECT {road_id_expr}::VARCHAR AS segment_id, COALESCE(CAST(misc.class AS VARCHAR), 'unclassified') AS road_class,
        COALESCE(CAST(misc.subclass AS VARCHAR), '<NULL>') AS road_subclass, {st_fr_expr} AS street_fr, {st_nl_expr} AS street_nl,
        {speed_expr} AS seg_speed_kmh, {cobble_expr} AS is_cobble, geometry
    FROM {road_src_expr} WHERE geometry IS NOT NULL AND COALESCE(CAST(misc.class AS VARCHAR), '') NOT IN ('motorway', 'service')
),
grouped AS (
    SELECT segment_id,
        FIRST(road_class ORDER BY CASE road_class WHEN 'primary' THEN 1 WHEN 'trunk' THEN 2 WHEN 'secondary' THEN 3
            WHEN 'tertiary' THEN 4 WHEN 'residential' THEN 5 WHEN 'living_street' THEN 6 WHEN 'pedestrian' THEN 7 ELSE 8 END) AS road_class,
        FIRST(road_subclass) AS road_subclass,
        FIRST(street_fr) FILTER (WHERE street_fr IS NOT NULL) AS street_fr,
        FIRST(street_nl) FILTER (WHERE street_nl IS NOT NULL) AS street_nl,
        MAX(seg_speed_kmh)::SMALLINT AS raw_speed_kmh, BOOL_OR(COALESCE(is_cobble, FALSE)) AS is_cobblestone_seg,
        ST_Multi(ST_LineMerge(ST_Union_Agg(geometry)))::GEOMETRY('EPSG:3812') AS geometry
    FROM raw_hab GROUP BY segment_id
)
SELECT segment_id, road_class, road_subclass, street_fr, street_nl,
    norm_lex(street_fr) AS street_norm_fr, norm_lex(street_nl) AS street_norm_nl,
    COALESCE(raw_speed_kmh, {default_speed_case_sql})::SMALLINT AS max_speed_kmh,
    COALESCE(is_cobblestone_seg, FALSE)::BOOLEAN AS is_cobblestone_seg, geometry,
    ST_XMin(geometry) AS xmin, ST_XMax(geometry) AS xmax, ST_YMin(geometry) AS ymin, ST_YMax(geometry) AS ymax
FROM grouped WHERE geometry IS NOT NULL AND ST_IsEmpty(geometry) = FALSE;
