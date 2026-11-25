-- core/sql/build_entity_store/01_line_h3.sql
-- [REG-H3-POLY-02], [GLOBAL-ARC-10], [GLOBAL-ARC-20] & [GLOBAL-ARC-37] Vectorized metric line densification and H3 vertex indexing.
WITH chunk_lines AS MATERIALIZED (
    SELECT id, h3_cell, geometry, theme, type, version, has_name, misc
    FROM {prepped_expr}
    WHERE batch_id IN ({batch_ids_str})
),
chunk_unnested AS (
    SELECT
        id,
        ST_Transform(
            ST_GeomFromWKB(unnest(ST_SegmentizeDumpPoints_UDF(ST_AsWKB(geometry), {segmentize_step_m}))),
            '{metric_crs}',
            'OGC:CRS84',
            true
        ) AS pt_wgs84
    FROM chunk_lines
),
chunk_h3 AS (
    SELECT
        id,
        {h3_agg_cols}
    FROM chunk_unnested
    GROUP BY id
)
SELECT
    s.id,
    s.h3_cell::BIGINT AS h3_cell,
    s.geometry::GEOMETRY('{metric_crs}') AS geometry,
    s.theme,
    s.type,
    s.version,
    s.has_name::BOOLEAN AS has_name,
    s.misc,
    {h3_select_cols}
FROM chunk_lines s
LEFT JOIN chunk_h3 h ON s.id = h.id;
