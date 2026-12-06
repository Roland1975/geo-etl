-- core/sql/overture_profile_territory_rules/03_poi_chains_and_quality.sql
-- [REG-DL-03] [GLOBAL-ARC-45] [GLOBAL-ARC-49] [GLOBAL-ARC-50] Exhaustive POI brand catalog (0 HAVING), compat chains & Places quality (streaming <= 4GB)

CREATE OR REPLACE TABLE {out_poi_catalog_table} AS
WITH places_brand AS (
    SELECT
        COALESCE(t.country_iso2, 'UNKNOWN')::VARCHAR AS country_iso2,
        COALESCE(NULLIF(TRIM(CAST(p.basic_category AS VARCHAR)), ''), 'unknown')::VARCHAR AS basic_cat,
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
        country_iso2, basic_cat, wd, bp_raw, nm_raw, bp_norm, nm_norm,
        CASE WHEN wd IS NOT NULL THEN 'wd:' || wd WHEN bp_norm IS NOT NULL THEN 'bp:' || bp_norm WHEN nm_norm IS NOT NULL THEN 'nm:' || nm_norm ELSE NULL END AS brand_key,
        CASE WHEN wd IS NOT NULL THEN 'wikidata' WHEN bp_norm IS NOT NULL THEN 'brand_primary' ELSE 'name_primary' END AS key_source,
        (wd IS NOT NULL OR bp_norm IS NOT NULL) AS has_explicit
    FROM places_brand
),
agg_brand AS (
    SELECT
        brand_key::VARCHAR AS brand_key,
        FIRST(key_source ORDER BY key_source ASC)::VARCHAR AS key_source,
        MAX(wd)::VARCHAR AS brand_wikidata,
        COALESCE(MAX(bp_raw), MODE(nm_raw))::VARCHAR AS brand_name_primary,
        COALESCE(MAX(bp_norm), MAX(nm_norm))::VARCHAR AS norm_name,
        COUNT(*)::BIGINT AS occurrence_count,
        COUNT(DISTINCT country_iso2)::INTEGER AS n_countries,
        COALESCE(string_agg(DISTINCT country_iso2, '|' ORDER BY country_iso2 ASC), 'UNKNOWN')::VARCHAR AS countries_pipe,
        COALESCE(string_agg(DISTINCT basic_cat, '|' ORDER BY basic_cat ASC), 'unknown')::VARCHAR AS primary_categories_pipe,
        COALESCE(MODE(basic_cat), 'unknown')::VARCHAR AS dominant_basic_category,
        BOOL_OR(has_explicit)::BOOLEAN AS has_explicit_brand,
        (COUNT(*) >= {min_chain_occurrences})::BOOLEAN AS is_chain
    FROM keyed_brand
    WHERE brand_key IS NOT NULL
    GROUP BY brand_key
),
probed_brand AS (
    SELECT *, LOWER(COALESCE(brand_name_primary, '') || ' ' || COALESCE(norm_name, '')) AS probe_txt
    FROM agg_brand
)
SELECT
    brand_key, key_source, brand_wikidata, brand_name_primary, norm_name,
    occurrence_count, n_countries, countries_pipe, primary_categories_pipe,
    dominant_basic_category, has_explicit_brand, is_chain,
    CASE
        WHEN regexp_matches(probe_txt, 'locker|pakket|parcel|paketshop|pickup|mondial relay|vinted go|amazon|bpost|postnl|la poste|dhl|dpd|gls|ups access point|hermes paket|hermes shop|hermes parcel|hermes depot') THEN 'PARCEL_LOCKER'
        WHEN dominant_basic_category = 'ev_charging_station' OR regexp_matches(probe_txt, 'charging|vianeo|allego|chargy|ionity|fastned|supercharger|evbox|shell recharge|totalenergies') THEN 'EV_CHARGING'
        WHEN dominant_basic_category IN ('atm', 'photo_booth') OR regexp_matches(probe_txt, 'photomaton|wash me|revolution laundry|\batm\b|\bcash\b|bancontact|batopin|kiosk|fotofix') THEN 'ATM_KIOSK'
        WHEN dominant_basic_category IN ('casino', 'betting_agency', 'gambling_and_betting') OR regexp_matches(probe_txt, 'lotto|loterie|betting|ladbrokes|circus|bingo|casino|pmu|fdj|westlotto|tipico') THEN 'BETTING_GAMBLING'
        WHEN dominant_basic_category IN ('food_and_beverage_store', 'supermarket', 'fashion_and_apparel_store', 'department_store', 'shopping_mall', 'discount_store', 'hardware_home_and_garden_store', 'electronics_store', 'sporting_goods_store', 'personal_care_and_beauty_store', 'bookstore', 'pharmacy', 'pharmacy_and_drug_store', 'grocery', 'grocery_store', 'retail') THEN 'RETAIL_LOCOMOTIVE'
        WHEN dominant_basic_category IN ('coffee_shop', 'casual_eatery', 'restaurant', 'cafe', 'bakery', 'bar', 'fast_food_restaurant', 'hotel', 'movie_theater', 'gym', 'fitness_studio') THEN 'HOSPITALITY_CHAIN'
        ELSE 'SERVICE_UTILITY'
    END::VARCHAR AS inferred_brand_kind
FROM probed_brand
ORDER BY brand_key ASC;

CREATE OR REPLACE TABLE {out_poi_chains_table} AS
SELECT
    brand_key, key_source, brand_wikidata, brand_name_primary, norm_name,
    occurrence_count, n_countries, has_explicit_brand, is_chain
FROM {out_poi_catalog_table}
WHERE has_explicit_brand OR is_chain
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
