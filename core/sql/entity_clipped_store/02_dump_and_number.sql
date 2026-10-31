-- core/sql/entity_clipped_store/02_dump_and_number.sql
-- VERSION ID: 01
-- [GLOBAL-ARC-10], [GLOBAL-ARC-37] & [REG-GEO-04] Dumps valid multipart fragments and recomputes child H3 arrays.

WITH dumped AS (
    SELECT
        entity_id, cell_cnt, h3_cell,
        ST_GeomFromWKB(unnest(parts_wkb)) AS part_geom,
        theme, type, version, has_name, misc {raw_h3_clause}
    FROM v_clip_intersected
    WHERE parts_wkb IS NOT NULL AND len(parts_wkb) > 0
),
numbered AS (
    SELECT
        entity_id, cell_cnt, h3_cell,
        row_number() OVER (PARTITION BY entity_id, h3_cell) AS part_idx,
        ST_Multi(part_geom)::GEOMETRY('EPSG:3812') AS geometry,
        theme, type, version, has_name, misc {raw_h3_clause}
    FROM dumped
    WHERE part_geom IS NOT NULL AND ST_IsEmpty(part_geom) = FALSE
)
SELECT
    (entity_id || '_' || printf('%x', h3_cell) || '_' || CAST(part_idx AS VARCHAR))::VARCHAR AS id,
    entity_id::VARCHAR AS entity_id,
    h3_cell::BIGINT AS h3_cell,
    geometry::GEOMETRY('EPSG:3812') AS geometry,
    theme::VARCHAR AS theme,
    type::VARCHAR AS type,
    version::INTEGER AS version,
    has_name::BOOLEAN AS has_name,
    misc {clip_h3_clause}
FROM numbered