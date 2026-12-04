-- core/sql/overture_profile_territory_rules/02_building_3d_and_part_calibration.sql
-- [REG-DL-03] [GLOBAL-ARC-45] [GLOBAL-ARC-49] [GLOBAL-ARC-50] Building 3D & building_part calibration (Arbitrage 4A, streaming <= 4GB)

CREATE OR REPLACE TEMP TABLE tmp_ov_bp_parent_meta AS
SELECT
    b.id::VARCHAR AS id,
    COALESCE(NULLIF(TRIM(CAST(b.subtype AS VARCHAR)), ''), 'unknown')::VARCHAR AS subtype,
    COALESCE(NULLIF(TRIM(CAST(b."class" AS VARCHAR)), ''), 'unknown')::VARCHAR AS "class"
FROM {bld_expr} AS b
WHERE b.id IN (
    SELECT DISTINCT building_id
    FROM ({bld_part_src_sql}) AS bp_ids
    WHERE building_id IS NOT NULL
);

CREATE OR REPLACE TABLE {out_bld_cal_table} AS
WITH unified_blds AS (
    SELECT
        FALSE AS is_part,
        COALESCE(NULLIF(TRIM(CAST(b.subtype AS VARCHAR)), ''), 'unknown')::VARCHAR AS subtype,
        COALESCE(NULLIF(TRIM(CAST(b."class" AS VARCHAR)), ''), 'unknown')::VARCHAR AS "class",
        CAST(b.height AS DOUBLE) AS height,
        CAST(b.num_floors AS INTEGER) AS num_floors,
        h3_latlng_to_cell_udf({bld_lat_expr}, {bld_lon_expr}, {active_res}) AS h3_cell
    FROM {bld_expr} AS b
    UNION ALL
    SELECT
        TRUE AS is_part,
        COALESCE(p.subtype, 'unknown')::VARCHAR AS subtype,
        COALESCE(p."class", 'unknown')::VARCHAR AS "class",
        CAST(bp.height AS DOUBLE) AS height,
        CAST(bp.num_floors AS INTEGER) AS num_floors,
        h3_latlng_to_cell_udf(bp.lat, bp.lon, {active_res}) AS h3_cell
    FROM ({bld_part_src_sql}) AS bp
    LEFT JOIN tmp_ov_bp_parent_meta AS p
        ON bp.building_id = p.id
)
SELECT
    COALESCE(t.country_iso2, 'UNKNOWN')::VARCHAR AS country_iso2,
    COALESCE(t.region_scope, 'UNKNOWN')::VARCHAR AS region_scope,
    u.subtype::VARCHAR AS subtype,
    u."class"::VARCHAR AS "class",
    COUNT(*) FILTER (WHERE NOT u.is_part)::BIGINT AS n_buildings,
    COUNT(*) FILTER (WHERE u.is_part)::BIGINT AS n_building_parts,
    COUNT(*)::BIGINT AS n_total_entities,
    ROUND(COALESCE(100.0 * COUNT(*) FILTER (WHERE u.height IS NOT NULL AND u.height > 0) / NULLIF(COUNT(*), 0), 0.0), 4)::DOUBLE AS pct_height,
    ROUND(COALESCE(100.0 * COUNT(*) FILTER (WHERE u.num_floors IS NOT NULL AND u.num_floors > 0) / NULLIF(COUNT(*), 0), 0.0), 4)::DOUBLE AS pct_floors,
    ROUND(MEDIAN(u.height) FILTER (WHERE u.height IS NOT NULL AND u.height > 0), 4)::DOUBLE AS med_height_m,
    ROUND(MEDIAN(u.num_floors::DOUBLE) FILTER (WHERE u.num_floors IS NOT NULL AND u.num_floors > 0), 4)::DOUBLE AS med_num_floors,
    ROUND(
        MEDIAN(u.height / u.num_floors::DOUBLE) FILTER (
            WHERE u.height IS NOT NULL AND u.height > 0
              AND u.num_floors IS NOT NULL AND u.num_floors > 0
              AND (u.height / u.num_floors::DOUBLE) BETWEEN 1.8 AND 10.0
        ),
        4
    )::DOUBLE AS med_floor_height_m
FROM unified_blds AS u
LEFT JOIN tmp_ov_cell_territory AS t
    ON u.h3_cell = t.h3_cell
GROUP BY 1, 2, 3, 4
ORDER BY country_iso2 ASC, region_scope ASC, subtype ASC, "class" ASC;
