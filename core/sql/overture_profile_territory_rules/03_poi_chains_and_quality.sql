-- core/sql/overture_profile_territory_rules/03_poi_chains_and_quality.sql
-- [REG-DL-03] [GLOBAL-ARC-45] [GLOBAL-ARC-49] [GLOBAL-ARC-50] POI brand chains & Places quality calibration (streaming <= 4GB)

CREATE OR REPLACE TABLE {out_poi_chains_table} AS
WITH places_brand AS (
    SELECT
        COALESCE(t.country_iso2, 'UNKNOWN')::VARCHAR AS country_iso2,
        NULLIF(TRIM(CAST(p.brand.wikidata AS VARCHAR)), '') AS wd,
        NULLIF(TRIM(CAST(p.brand.names."primary" AS VARCHAR)), '') AS bp_raw,
        NULLIF(TRIM(CAST(p.names."primary" AS VARCHAR)), '') AS nm_raw,
        NULLIF(TRIM(regexp_replace(strip_accents(REPLACE(LOWER(COALESCE(NULLIF(TRIM(CAST(p.brand.names."primary" AS VARCHAR)), ''), '')), 'ß', 'ss')), '[^a-z0-9]+', ' ', 'g')), '') AS bp_norm,
        NULLIF(TRIM(regexp_replace(strip_accents(REPLACE(LOWER(COALESCE(NULLIF(TRIM(CAST(p.names."primary" AS VARCHAR)), ''), '')), 'ß', 'ss')), '[^a-z0-9]+', ' ', 'g')), '') AS nm_norm
    FROM {places_expr} AS p
    LEFT JOIN tmp_ov_cell_territory AS t
        ON h3_latlng_to_cell_udf({places_lat_expr}, {places_lon_expr}, {active_res}) = t.h3_cell
),
keyed_brand AS (
    SELECT
        country_iso2, wd, bp_raw, nm_raw, bp_norm, nm_norm,
        CASE
            WHEN wd IS NOT NULL THEN 'wd:' || wd
            WHEN bp_norm IS NOT NULL THEN 'bp:' || bp_norm
            WHEN nm_norm IS NOT NULL THEN 'nm:' || nm_norm
            ELSE NULL
        END AS brand_key,
        CASE
            WHEN wd IS NOT NULL THEN 'wikidata'
            WHEN bp_norm IS NOT NULL THEN 'brand_primary'
            ELSE 'name_primary'
        END AS key_source,
        (wd IS NOT NULL OR bp_norm IS NOT NULL) AS has_explicit
    FROM places_brand
)
SELECT
    brand_key::VARCHAR AS brand_key,
    FIRST(key_source ORDER BY key_source ASC)::VARCHAR AS key_source,
    MAX(wd)::VARCHAR AS brand_wikidata,
    COALESCE(MAX(bp_raw), MODE(nm_raw))::VARCHAR AS brand_name_primary,
    COALESCE(MAX(bp_norm), MAX(nm_norm))::VARCHAR AS norm_name,
    COUNT(*)::BIGINT AS occurrence_count,
    COUNT(DISTINCT country_iso2)::INTEGER AS n_countries,
    BOOL_OR(has_explicit)::BOOLEAN AS has_explicit_brand,
    (COUNT(*) >= {min_chain_occurrences})::BOOLEAN AS is_chain
FROM keyed_brand
WHERE brand_key IS NOT NULL
GROUP BY brand_key
HAVING BOOL_OR(has_explicit) OR COUNT(*) >= {min_chain_occurrences}
ORDER BY brand_key ASC;

CREATE OR REPLACE TABLE {out_places_quality_table} AS
SELECT
    COALESCE(t.country_iso2, 'UNKNOWN')::VARCHAR AS country_iso2,
    COALESCE(NULLIF(TRIM(CAST(p.basic_category AS VARCHAR)), ''), 'unknown')::VARCHAR AS basic_category,
    COUNT(*)::BIGINT AS n_places,
    ROUND(QUANTILE_CONT(CAST(p.confidence AS DOUBLE), 0.25) FILTER (WHERE p.confidence IS NOT NULL), 4)::DOUBLE AS conf_p25,
    ROUND(QUANTILE_CONT(CAST(p.confidence AS DOUBLE), 0.50) FILTER (WHERE p.confidence IS NOT NULL), 4)::DOUBLE AS conf_p50,
    ROUND(QUANTILE_CONT(CAST(p.confidence AS DOUBLE), 0.75) FILTER (WHERE p.confidence IS NOT NULL), 4)::DOUBLE AS conf_p75,
    ROUND(QUANTILE_CONT(CAST(p.confidence AS DOUBLE), 0.90) FILTER (WHERE p.confidence IS NOT NULL), 4)::DOUBLE AS conf_p90,
    ROUND(COALESCE(100.0 * COUNT(*) FILTER (WHERE p.operating_status IS NULL OR TRIM(CAST(p.operating_status AS VARCHAR)) = '') / NULLIF(COUNT(*), 0), 0.0), 4)::DOUBLE AS pct_status_null,
    ROUND(COALESCE(100.0 * COUNT(*) FILTER (WHERE LOWER(TRIM(COALESCE(CAST(p.operating_status AS VARCHAR), ''))) = 'open') / NULLIF(COUNT(*), 0), 0.0), 4)::DOUBLE AS pct_status_open,
    ROUND(COALESCE(100.0 * COUNT(*) FILTER (WHERE LOWER(TRIM(COALESCE(CAST(p.operating_status AS VARCHAR), ''))) IN ('closed', 'permanently_closed', 'temporarily_closed')) / NULLIF(COUNT(*), 0), 0.0), 4)::DOUBLE AS pct_status_closed,
    ROUND(COALESCE(100.0 * COUNT(*) FILTER (WHERE p.operating_status IS NOT NULL AND TRIM(CAST(p.operating_status AS VARCHAR)) != '' AND LOWER(TRIM(COALESCE(CAST(p.operating_status AS VARCHAR), ''))) NOT IN ('open', 'closed', 'permanently_closed', 'temporarily_closed')) / NULLIF(COUNT(*), 0), 0.0), 4)::DOUBLE AS pct_status_other
FROM {places_expr} AS p
LEFT JOIN tmp_ov_cell_territory AS t
    ON h3_latlng_to_cell_udf({places_lat_expr}, {places_lon_expr}, {active_res}) = t.h3_cell
GROUP BY 1, 2
ORDER BY country_iso2 ASC, basic_category ASC;
