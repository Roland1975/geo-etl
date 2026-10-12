-- steps/sql/audit_fs_metrics.sql
-- VERSION ID: 02
SELECT 
    -- Places
    COALESCE(SUM(len(places_ids)), 0) AS total_places,
    COALESCE(AVG(len(places_ids)), 0.0) AS avg_places,
    COALESCE(MAX(len(places_ids)), 0) AS max_places,
    COALESCE(approx_quantile(len(places_ids), 0.5), 0.0) AS med_places,
    COALESCE(STDDEV_SAMP(len(places_ids)), 0.0) AS std_places,
    -- Transportation Segments
    COALESCE(SUM(len(transportation_segment_ids)), 0) AS total_segments,
    COALESCE(AVG(len(transportation_segment_ids)), 0.0) AS avg_segments,
    COALESCE(MAX(len(transportation_segment_ids)), 0) AS max_segments,
    COALESCE(approx_quantile(len(transportation_segment_ids), 0.5), 0.0) AS med_segments,
    COALESCE(STDDEV_SAMP(len(transportation_segment_ids)), 0.0) AS std_segments,
    -- Transit Stops
    COALESCE(SUM(len(transit_stops_ids)), 0) AS total_transit,
    COALESCE(AVG(len(transit_stops_ids)), 0.0) AS avg_transit,
    COALESCE(MAX(len(transit_stops_ids)), 0) AS max_transit,
    COALESCE(approx_quantile(len(transit_stops_ids), 0.5), 0.0) AS med_transit,
    COALESCE(STDDEV_SAMP(len(transit_stops_ids)), 0.0) AS std_transit
FROM read_parquet('{str_path}')