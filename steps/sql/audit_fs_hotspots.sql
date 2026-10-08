-- steps/sql/audit_s3_hotspots.sql
-- VERSION ID: 01
SELECT printf('%x', h3_index) AS h3_index_hex, 
       (len(places_ids) + len(buildings_ids) + len(transportation_segment_ids) + 
        len(transportation_connector_ids) + len(addresses_ids) + len(infrastructure_ids) + len(water_ids) +
        len(transit_stops_ids) + len(transit_routes_ids)) as cnt 
FROM read_parquet('{str_path}')
WHERE h3_index IS NOT NULL
ORDER BY cnt DESC 
LIMIT 5