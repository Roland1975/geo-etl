-- steps/sql/audit_fs_metrics.sql
-- VERSION ID: 03
SELECT 
    COALESCE((SELECT SUM(len(places_ids)) FROM read_parquet('{str_path}')), 0) AS t_p,
    COALESCE((SELECT APPROX_COUNT_DISTINCT(x) FROM (SELECT unnest(places_ids) AS x FROM read_parquet('{str_path}'))), 0) AS u_p,
    COALESCE((SELECT SUM(len(buildings_part_ids)) FROM read_parquet('{str_path}')), 0) AS t_b,
    COALESCE((SELECT APPROX_COUNT_DISTINCT(x) FROM (SELECT unnest(buildings_part_ids) AS x FROM read_parquet('{str_path}'))), 0) AS u_b,
    COALESCE((SELECT SUM(len(transportation_segment_ids)) FROM read_parquet('{str_path}')), 0) AS t_s,
    COALESCE((SELECT APPROX_COUNT_DISTINCT(x) FROM (SELECT unnest(transportation_segment_ids) AS x FROM read_parquet('{str_path}'))), 0) AS u_s,
    COALESCE((SELECT SUM(len(transportation_connector_ids)) FROM read_parquet('{str_path}')), 0) AS t_c,
    COALESCE((SELECT APPROX_COUNT_DISTINCT(x) FROM (SELECT unnest(transportation_connector_ids) AS x FROM read_parquet('{str_path}'))), 0) AS u_c,
    COALESCE((SELECT SUM(len(infrastructure_ids)) FROM read_parquet('{str_path}')), 0) AS t_i,
    COALESCE((SELECT APPROX_COUNT_DISTINCT(x) FROM (SELECT unnest(infrastructure_ids) AS x FROM read_parquet('{str_path}'))), 0) AS u_i,
    COALESCE((SELECT SUM(len(water_ids)) FROM read_parquet('{str_path}')), 0) AS t_w,
    COALESCE((SELECT APPROX_COUNT_DISTINCT(x) FROM (SELECT unnest(water_ids) AS x FROM read_parquet('{str_path}'))), 0) AS u_w,
    COALESCE((SELECT SUM(len(transit_stops_ids)) FROM read_parquet('{str_path}')), 0) AS t_ts,
    COALESCE((SELECT APPROX_COUNT_DISTINCT(x) FROM (SELECT unnest(transit_stops_ids) AS x FROM read_parquet('{str_path}'))), 0) AS u_ts,
    COALESCE((SELECT SUM(len(transit_routes_ids)) FROM read_parquet('{str_path}')), 0) AS t_tr,
    COALESCE((SELECT APPROX_COUNT_DISTINCT(x) FROM (SELECT unnest(transit_routes_ids) AS x FROM read_parquet('{str_path}'))), 0) AS u_tr;