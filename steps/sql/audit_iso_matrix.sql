-- steps/sql/audit_iso_matrix.sql
-- VERSION ID: 03
WITH unique_origins AS (
    SELECT
        origin_h3_res10,
        costing,
        contour,
        {area_km2_expr} AS area_km2,
        {is_valid_expr} AS is_valid_geom,
        {is_island_expr} AS is_island
    FROM read_parquet('{str_path}')
    GROUP BY origin_h3_res10, costing, contour
)
SELECT
    costing,
    contour,
    COUNT(*) AS iso_count,
    COUNT(DISTINCT origin_h3_res10) AS unique_origins,
    MIN(area_km2) AS min_reach,
    MAX(area_km2) AS max_reach,
    AVG(area_km2) AS avg_reach,
    APPROX_QUANTILE(area_km2, 0.5) AS med_reach,
    STDDEV(area_km2) AS std_reach,
    SUM(CASE WHEN is_valid_geom = FALSE THEN 1 ELSE 0 END) AS invalid_count,
    SUM(CASE WHEN is_island = TRUE THEN 1 ELSE 0 END) AS island_count
FROM unique_origins
GROUP BY costing, contour
ORDER BY costing, contour