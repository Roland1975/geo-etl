-- steps/sql/audit_s3_metrics.sql
-- VERSION ID: 01
SELECT 
    (SELECT SUM(len(places_ids)) FROM read_parquet('{str_path}')),
    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(places_ids) AS e FROM read_parquet('{str_path}'))),
    (SELECT SUM(len(buildings_ids)) FROM read_parquet('{str_path}')),
    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(buildings_ids) AS e FROM read_parquet('{str_path}'))),
    (SELECT SUM(len(transportation_segment_ids)) FROM read_parquet('{str_path}')),
    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(transportation_segment_ids) AS e FROM read_parquet('{str_path}'))),
    (SELECT SUM(len(transportation_connector_ids)) FROM read_parquet('{str_path}')),
    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(transportation_connector_ids) AS e FROM read_parquet('{str_path}'))),
    (SELECT SUM(len(addresses_ids)) FROM read_parquet('{str_path}')),
    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(addresses_ids) AS e FROM read_parquet('{str_path}'))),
    (SELECT SUM(len(infrastructure_ids)) FROM read_parquet('{str_path}')),
    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(infrastructure_ids) AS e FROM read_parquet('{str_path}'))),
    (SELECT SUM(len(water_ids)) FROM read_parquet('{str_path}')),
    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(water_ids) AS e FROM read_parquet('{str_path}'))),
    (SELECT SUM(len(transit_stops_ids)) FROM read_parquet('{str_path}')),
    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(transit_stops_ids) AS e FROM read_parquet('{str_path}'))),
    (SELECT SUM(len(transit_routes_ids)) FROM read_parquet('{str_path}')),
    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(transit_routes_ids) AS e FROM read_parquet('{str_path}')))