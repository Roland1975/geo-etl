-- steps/sql/audit_fs_hotspots.sql
-- VERSION ID: 04
SELECT printf('%x', h3_index) AS h3_index_hex, 
       COUNT(entity_id) as cnt 
FROM read_parquet('{str_path}')
WHERE h3_index IS NOT NULL
GROUP BY h3_index
ORDER BY cnt DESC 
LIMIT 5;