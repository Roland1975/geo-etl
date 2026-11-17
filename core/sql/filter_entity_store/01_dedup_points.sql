-- core/sql/filter_entity_store/01_dedup_points.sql
-- VERSION ID: 06
-- [REG-FLT-DEDUP-01], [REG-FLT-DEDUP-02], [GLOBAL-ARC-10] & [GLOBAL-ARC-37] Single-pass centroid transformation and vectorized H3 anti-stacking deduplication.
WITH pre_filtered AS (
    SELECT
        *,
        {entity_id_expr}::VARCHAR AS _resolved_entity_id,
        {h3_cell_expr} AS _resolved_h3_cell,
        {has_name_expr} AS _resolved_has_name,
        ST_Centroid(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84', true)) AS pt_wgs84
    FROM {source_expression}
    WHERE {full_where}
),
indexed_pts AS (
    SELECT
        *,
        h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), {dedup_h3_resolution}) AS dedup_cell,
        {dedup_key_expr} AS dedup_key
    FROM pre_filtered
),
grouped AS (
    SELECT
        FIRST(id ORDER BY id ASC) AS master_id,
        list(_resolved_entity_id ORDER BY id ASC) AS all_entity_ids,
        FIRST(_resolved_h3_cell ORDER BY id ASC) AS h3_cell,
        FIRST(geometry ORDER BY id ASC) AS geometry,
        theme,
        type,
        FIRST(version ORDER BY id ASC) AS version,
        BOOL_OR(_resolved_has_name) AS has_name,
        FIRST(misc ORDER BY id ASC) AS misc
        {h3_aggs_str}
    FROM indexed_pts
    GROUP BY theme, type, dedup_cell, dedup_key
)
SELECT
    master_id::VARCHAR AS id,
    all_entity_ids[1]::VARCHAR AS entity_id,
    h3_cell::BIGINT AS h3_cell,
    COALESCE(all_entity_ids[2:], []::VARCHAR[]) AS siblings_ids,
    geometry::GEOMETRY('EPSG:3812') AS geometry,
    theme,
    type,
    version,
    has_name::BOOLEAN AS has_name,
    misc
    {h3_cols_str}
FROM grouped;
