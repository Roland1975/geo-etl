-- steps/sql/qa_hub_buildings.sql
-- VERSION ID: 01
WITH raw_buildings AS (
    SELECT
        b.id,
        CAST(to_json(b.misc) AS VARCHAR) AS misc_json,
        ST_X(ST_Centroid(ST_Transform(b.geometry, 'EPSG:3812', 'OGC:CRS84'))) AS lon,
        ST_Y(ST_Centroid(ST_Transform(b.geometry, 'EPSG:3812', 'OGC:CRS84'))) AS lat,
        {select_f2f}
    FROM read_parquet('{filtered_buildings_path}') b
    {f2f_join}
    WHERE b.id IN (
        SELECT DISTINCT fs.entity_id
        FROM read_parquet('{matrix_file_path}') m
        JOIN read_parquet('{fs_file_path}') fs ON m.{cell_col} = fs.h3_index
        WHERE m.origin_h3_res10 = {origin_h3} AND fs.theme = 'buildings'
    )
)
SELECT
    id,
    misc_json,
    lon,
    lat,
    found,
    facing_segments_json,
    json_extract_string(misc_json, '$.subtype') AS sql_subtype,
    json_extract_string(misc_json, '$.class') AS sql_class
FROM raw_buildings