-- steps/sql/audit_metrics.sql
-- VERSION ID: 04
SELECT 
    costing, contour,
    COUNT(origin_h3_cell) as total_origins,
    AVG(accessible_places_count) as avg_places,
    MAX(accessible_places_count) as max_places,
    AVG(accessible_transit_stops_count) as avg_transit,
    MAX(accessible_transit_stops_count) as max_transit,
    AVG(accessible_transit_routes_count) as avg_routes,
    MAX(accessible_transit_routes_count) as max_routes,
    SUM(CASE WHEN accessible_places_count = 0 AND accessible_transit_stops_count = 0 AND accessible_transit_routes_count = 0 THEN 1 ELSE 0 END) as zero_access
FROM read_parquet('{str_path}')
GROUP BY costing, contour