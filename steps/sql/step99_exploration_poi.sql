-- steps/sql/step99_exploration_poi.sql
-- VERSION ID: 02
SELECT 
    id, 
    misc.category AS primary_category,
    try_cast(misc.confidence AS FLOAT) AS confidence,
    misc.name AS name,
    misc.phones[1] AS phone,
    misc.websites[1] AS website
FROM read_parquet('{poi_file_path}')
WHERE misc.category IS NOT NULL
ORDER BY confidence DESC
LIMIT 100