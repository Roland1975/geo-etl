-- core/sql/filter_entity_store_dedup_points.sql
-- VERSION ID: 02
-- [REG-FLT-DEDUP-01] & [GLOBAL-ARC-37] Single-pass centroid transformation and vectorized H3 anti-stacking deduplication.
WITH pre_filtered AS (
    SELECT
        *,
        ST_Centroid(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84')) AS pt_wgs84
    FROM {source_expression}
    WHERE {full_where}
),
indexed_pts AS (
    SELECT
        *,
        h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), {dedup_h3_resolution}) AS dedup_cell,
        CAST(to_json(misc) AS VARCHAR) AS misc_json
    FROM pre_filtered
),
grouped AS (
    SELECT
        list(id) AS all_ids,
        FIRST(geometry) AS geometry,
        theme,
        type,
        FIRST(version) AS version,
        FIRST(misc) AS misc
        {h3_aggs_str}
    FROM indexed_pts
    GROUP BY theme, type, dedup_cell, misc_json
)
SELECT
    all_ids[1] AS id,
    COALESCE(all_ids[2:], []::VARCHAR[]) AS siblings_ids,
    geometry::GEOMETRY('EPSG:3812') AS geometry,
    theme,
    type,
    version,
    misc
    {h3_cols_str}
FROM grouped;