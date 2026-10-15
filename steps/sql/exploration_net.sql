-- steps/sql/exploration_net.sql
-- VERSION ID: 03
SELECT 
    id, 
    misc."class" AS road_class,
    misc.name AS name,
    misc.speed_limits[1].max_speed."value" AS max_speed_limit,
    misc.road_surface[1]."value" AS surface
FROM read_parquet('{net_file_path}')
WHERE misc."class" IS NOT NULL
LIMIT 100