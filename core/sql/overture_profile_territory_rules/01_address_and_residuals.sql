-- core/sql/overture_profile_territory_rules/01_address_and_residuals.sql
-- [REG-DL-03] [GLOBAL-ARC-45] [GLOBAL-ARC-49] [GLOBAL-ARC-50] Address profiling & Top-K unmatched residuals (streaming <= 4GB, 0 UNNEST)

CREATE OR REPLACE TEMP TABLE tmp_ov_cell_territory AS
SELECT h3_cell::BIGINT AS h3_cell, COALESCE(NULLIF(TRIM(country_iso2), ''), 'UNKNOWN')::VARCHAR AS country_iso2,
       COALESCE(NULLIF(TRIM(region_scope), ''), 'UNKNOWN')::VARCHAR AS region_scope, COALESCE(NULLIF(TRIM(language_zone), ''), 'UNKNOWN')::VARCHAR AS language_zone
FROM {div_bridge_expr}
QUALIFY ROW_NUMBER() OVER (PARTITION BY h3_cell ORDER BY CASE hierarchy_level WHEN 4 THEN 1 WHEN 5 THEN 2 WHEN 3 THEN 3 WHEN 2 THEN 4 ELSE 5 END ASC, division_id ASC) = 1;

CREATE OR REPLACE TABLE {out_addr_profile_table} AS
WITH addr_raw AS (
    SELECT COALESCE(t.country_iso2, NULLIF(UPPER(TRIM(CAST(a.country AS VARCHAR))), ''), 'UNKNOWN')::VARCHAR AS country_iso2,
           COALESCE(t.region_scope, 'UNKNOWN')::VARCHAR AS region_scope, COALESCE(t.language_zone, 'UNKNOWN')::VARCHAR AS language_zone,
           COALESCE(NULLIF(TRIM(CAST(a.sources[1].dataset AS VARCHAR)), ''), 'UNKNOWN')::VARCHAR AS source_dataset,
           NULLIF(TRIM(CAST(a.street AS VARCHAR)), '') AS street_clean, NULLIF(TRIM(CAST(a.number AS VARCHAR)), '') AS number_clean,
           NULLIF(TRIM(CAST(a.unit AS VARCHAR)), '') AS unit_raw, UPPER(NULLIF(TRIM(CAST(a.unit AS VARCHAR)), '')) AS unit_upper,
           NULLIF(TRIM(CAST(a.postcode AS VARCHAR)), '') AS pc_clean
    FROM {addr_expr} AS a
    LEFT JOIN tmp_ov_cell_territory AS t ON h3_latlng_to_cell_udf({addr_lat_expr}, {addr_lon_expr}, {active_res}) = t.h3_cell
),
addr_cls AS (
    SELECT country_iso2, region_scope, language_zone, source_dataset, street_clean, number_clean, unit_raw, pc_clean,
           CASE WHEN pc_clean IS NOT NULL THEN regexp_replace(regexp_replace(pc_clean, '[A-Za-z]', 'A', 'g'), '[0-9]', 'D', 'g') END AS pc_shape,
           CASE
               WHEN unit_upper IS NULL THEN NULL
               WHEN {unit_exclude_case_sql} THEN 'EXCLUDED_MAILBOX_OR_BOX'
               WHEN ({unit_hundred_case_sql}) OR ({unit_prefix_case_sql}) THEN 'DECODED_FLOOR'
               WHEN regexp_matches(unit_upper, '^[A-Z]$') OR (country_iso2 = 'NL' AND regexp_matches(LOWER(unit_upper), '^(?:[a-z]-[0-9]+|g[0-9]+)$')) THEN 'HOUSE_LETTER_UNIT'
               ELSE 'UNMATCHED_RESIDUAL'
           END AS unit_cls
    FROM addr_raw
)
SELECT
    country_iso2::VARCHAR AS country_iso2, region_scope::VARCHAR AS region_scope,
    language_zone::VARCHAR AS language_zone, source_dataset::VARCHAR AS source_dataset,
    COUNT(*)::BIGINT AS n_addresses,
    ROUND(COALESCE(100.0 * COUNT(*) FILTER (WHERE street_clean IS NOT NULL) / NULLIF(COUNT(*), 0), 0.0), 4)::DOUBLE AS pct_street,
    ROUND(COALESCE(100.0 * COUNT(*) FILTER (WHERE number_clean IS NOT NULL) / NULLIF(COUNT(*), 0), 0.0), 4)::DOUBLE AS pct_number,
    ROUND(COALESCE(100.0 * COUNT(*) FILTER (WHERE unit_raw IS NOT NULL) / NULLIF(COUNT(*), 0), 0.0), 4)::DOUBLE AS pct_unit,
    ROUND(COALESCE(100.0 * COUNT(*) FILTER (WHERE pc_clean IS NOT NULL) / NULLIF(COUNT(*), 0), 0.0), 4)::DOUBLE AS pct_postcode,
    COALESCE(MODE(pc_shape) FILTER (WHERE pc_shape IS NOT NULL), 'NONE')::VARCHAR AS postcode_regex_dominant,
    ROUND(COALESCE(100.0 * COUNT(*) FILTER (WHERE unit_cls = 'DECODED_FLOOR') / NULLIF(COUNT(*) FILTER (WHERE unit_raw IS NOT NULL), 0), 0.0), 4)::DOUBLE AS pct_unit_floor_decoded,
    ROUND(COALESCE(100.0 * COUNT(*) FILTER (WHERE unit_cls IN ('EXCLUDED_MAILBOX_OR_BOX', 'HOUSE_LETTER_UNIT')) / NULLIF(COUNT(*) FILTER (WHERE unit_raw IS NOT NULL), 0), 0.0), 4)::DOUBLE AS pct_unit_excluded,
    ROUND(COALESCE(100.0 * COUNT(*) FILTER (WHERE unit_cls = 'UNMATCHED_RESIDUAL') / NULLIF(COUNT(*) FILTER (WHERE unit_raw IS NOT NULL), 0), 0.0), 4)::DOUBLE AS pct_unit_unmatched,
    ROUND(COALESCE(100.0 * COUNT(*) FILTER (WHERE contains(COALESCE(street_clean, ''), 'ß')) / NULLIF(COUNT(*) FILTER (WHERE street_clean IS NOT NULL), 0), 0.0), 4)::DOUBLE AS pct_street_eszett,
    ROUND(COALESCE(100.0 * COUNT(*) FILTER (WHERE strpos(COALESCE(street_clean, ''), ' - ') > 0) / NULLIF(COUNT(*) FILTER (WHERE street_clean IS NOT NULL), 0), 0.0), 4)::DOUBLE AS pct_street_bilingual_dash,
    (COALESCE(100.0 * COUNT(*) FILTER (WHERE unit_raw IS NOT NULL) / NULLIF(COUNT(*), 0), 0.0) >= {unit_3d_signal_min_pct})::BOOLEAN AS has_unit_3d_signal
FROM addr_cls
GROUP BY 1, 2, 3, 4
ORDER BY country_iso2 ASC, region_scope ASC, language_zone ASC, source_dataset ASC;

CREATE OR REPLACE TABLE {out_addr_residuals_table} AS
WITH addr_res_src AS (
    SELECT COALESCE(t.country_iso2, NULLIF(UPPER(TRIM(CAST(a.country AS VARCHAR))), ''), 'UNKNOWN')::VARCHAR AS country_iso2,
           COALESCE(t.language_zone, 'UNKNOWN')::VARCHAR AS language_zone,
           NULLIF(TRIM(CAST(a.street AS VARCHAR)), '') AS street_clean, NULLIF(TRIM(CAST(a.number AS VARCHAR)), '') AS number_clean,
           NULLIF(TRIM(CAST(a.unit AS VARCHAR)), '') AS unit_raw, UPPER(NULLIF(TRIM(CAST(a.unit AS VARCHAR)), '')) AS unit_upper,
           NULLIF(TRIM(CAST(a.postcode AS VARCHAR)), '') AS pc_clean,
           LOWER(strip_accents(REPLACE(split_part(COALESCE(NULLIF(TRIM(CAST(a.street AS VARCHAR)), ''), ''), ' ', 1), 'ß', 'ss'))) AS street_pfx
    FROM {addr_expr} AS a
    LEFT JOIN tmp_ov_cell_territory AS t ON h3_latlng_to_cell_udf({addr_lat_expr}, {addr_lon_expr}, {active_res}) = t.h3_cell
),
raw_res AS (
    SELECT country_iso2, language_zone, 'unit'::VARCHAR AS field_name, regexp_replace(unit_upper, '[0-9]+', '#', 'g') AS normalized_pattern, unit_raw AS sample_raw
    FROM addr_res_src
    WHERE unit_upper IS NOT NULL AND NOT ({unit_exclude_case_sql}) AND NOT ({unit_hundred_case_sql}) AND NOT ({unit_prefix_case_sql})
      AND NOT (regexp_matches(unit_upper, '^[A-Z]$') OR (country_iso2 = 'NL' AND regexp_matches(LOWER(unit_upper), '^(?:[a-z]-[0-9]+|g[0-9]+)$')))
    UNION ALL
    SELECT country_iso2, language_zone, 'number'::VARCHAR, regexp_replace(number_clean, '[0-9]+', '#', 'g'), number_clean
    FROM addr_res_src WHERE number_clean IS NOT NULL AND NOT regexp_matches(number_clean, '^[0-9]+[A-Za-z]?$')
    UNION ALL
    SELECT country_iso2, language_zone, 'postcode'::VARCHAR, regexp_replace(regexp_replace(pc_clean, '[A-Za-z]', 'A', 'g'), '[0-9]', 'D', 'g'), pc_clean
    FROM addr_res_src WHERE pc_clean IS NOT NULL AND NOT regexp_matches(pc_clean, '^(?:[0-9]{4,5}|[0-9]{4}\s?[A-Za-z]{2}|[A-Za-z]{1,2}-[0-9]{4,5})$')
    UNION ALL
    SELECT country_iso2, language_zone, 'street_prefix'::VARCHAR, street_pfx, street_clean
    FROM addr_res_src WHERE street_clean IS NOT NULL AND strpos(street_clean, ' ') > 0 AND length(street_pfx) >= 2 AND street_pfx NOT IN ({known_street_prefixes_in_sql})
),
agg_res AS (
    SELECT country_iso2, language_zone, field_name, COALESCE(NULLIF(normalized_pattern, ''), 'UNKNOWN')::VARCHAR AS normalized_pattern,
           COUNT(*)::BIGINT AS row_count, FIRST(sample_raw)::VARCHAR AS sample_raw_value
    FROM raw_res GROUP BY 1, 2, 3, 4
),
top_k_res AS (
    SELECT country_iso2, language_zone, field_name, normalized_pattern, row_count,
           ROUND(COALESCE(100.0 * row_count / NULLIF(SUM(row_count) OVER (PARTITION BY country_iso2, language_zone, field_name), 0), 0.0), 4)::DOUBLE AS share_pct,
           sample_raw_value
    FROM agg_res
    QUALIFY ROW_NUMBER() OVER (PARTITION BY country_iso2, language_zone, field_name ORDER BY row_count DESC, normalized_pattern ASC) <= {residuals_top_k}
)
SELECT country_iso2, language_zone, field_name, normalized_pattern, row_count, share_pct, sample_raw_value
FROM top_k_res
ORDER BY country_iso2 ASC, language_zone ASC, field_name ASC, row_count ASC;
