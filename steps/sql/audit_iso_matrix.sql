-- steps/sql/audit_iso_matrix.sql
-- VERSION ID: 02
WITH unique_origins AS (
    SELECT DISTINCT origin_h3_res10, costing, contour, geom_h3_hull, {is_island_expr}
    FROM read_parquet('{str_path}')
)
SELECT 
    costing, contour,
    COUNT(*) as iso_count,
    COUNT(DISTINCT origin_h3_res10) as unique_origins,
    MIN(ST_Area(geom_h3_hull))/1000000.0 as min_reach,
    MAX(ST_Area(geom_h3_hull))/1000000.0 as max_reach,
    AVG(ST_Area(geom_h3_hull))/1000000.0 as avg_reach,
    APPROX_QUANTILE(ST_Area(geom_h3_hull), 0.5)/1000000.0 as med_reach,
    STDDEV(ST_Area(geom_h3_hull))/1000000.0 as std_reach,
    SUM(CASE WHEN ST_IsValid(geom_h3_hull) = false THEN 1 ELSE 0 END) as invalid_count,
    SUM(CASE WHEN is_island = TRUE THEN 1 ELSE 0 END) as island_count
FROM unique_origins
GROUP BY costing, contour
ORDER BY costing, contour