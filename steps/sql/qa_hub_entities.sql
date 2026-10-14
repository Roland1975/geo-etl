-- steps/sql/qa_hub_entities.sql
-- VERSION ID: 01
WITH accessible_ids AS (
    SELECT DISTINCT fs.entity_id
    FROM read_parquet('{matrix_file_path}') m
    JOIN read_parquet('{fs_file_path}') fs ON m.{cell_col} = fs.h3_index
    WHERE m.origin_h3_res10 = {origin_h3} AND fs.theme = '{theme}'
),
grouped_entities AS (
    SELECT
        t.id,
        CAST(to_json(FIRST(t.misc)) AS VARCHAR) AS misc_json,
        ST_X(ST_Centroid(ST_Transform(FIRST(t.geometry), 'EPSG:3812', 'OGC:CRS84'))) AS lon,
        ST_Y(ST_Centroid(ST_Transform(FIRST(t.geometry), 'EPSG:3812', 'OGC:CRS84'))) AS lat,
        COUNT(DISTINCT a.entity_id) AS represented_count
    FROM read_parquet('{target_table_path}') t
    JOIN accessible_ids a ON {join_cond}
    GROUP BY t.id
)
SELECT
    id,
    misc_json,
    lon,
    lat,
    represented_count,
    json_extract_string(misc_json, '$.name') AS sql_name,
    json_extract_string(misc_json, '$.basic_category') AS sql_basic_category,
    json_extract_string(misc_json, '$.category') AS sql_category,
    json_extract_string(misc_json, '$.operator') AS sql_operator
FROM grouped_entities