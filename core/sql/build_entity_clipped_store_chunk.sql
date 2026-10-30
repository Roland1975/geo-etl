-- core/sql/build_entity_clipped_store_chunk.sql
-- VERSION ID: 01
-- [GLOBAL-ARC-10], [GLOBAL-ARC-22], [GLOBAL-ARC-37] & [REG-GEO-04] Physical H3 cell intersection & multipart dump.

WITH unnested_entities AS (
    SELECT
        id AS entity_id,
        len({target_h3_col}) AS cell_cnt,
        unnest({target_h3_col})::BIGINT AS h3_cell,
        geometry,
        CASE
            WHEN '{strategy}' != 'mixed' THEN '{strategy}'
            WHEN ST_GeometryType(geometry) IN ('POLYGON', 'MULTIPOLYGON') THEN 'polygon'
            WHEN ST_GeometryType(geometry) IN ('LINESTRING', 'MULTILINESTRING') THEN 'line'
            ELSE 'point'
        END AS eff_strategy,
        theme,
        type,
        version,
        {has_name_in},
        misc {raw_h3_clause}
    FROM {prepped_expr}
    WHERE batch_id IN ({batch_ids_str})
),
distinct_cells AS (
    SELECT DISTINCT
        h3_cell,
        ST_Transform(
            ST_GeomFromText(h3_to_polygon_wkt(h3_cell)),
            'OGC:CRS84',
            'EPSG:3812',
            true
        ) AS cell_geom_3812
    FROM unnested_entities
    WHERE cell_cnt > 1
),
intersected AS (
    SELECT
        u.entity_id,
        u.cell_cnt,
        u.h3_cell,
        CASE
            WHEN u.cell_cnt = 1 THEN [ST_AsWKB(ST_Multi(u.geometry))]
            ELSE ST_ExtractMultiParts_UDF(
                ST_AsWKB(ST_Intersection(u.geometry, c.cell_geom_3812)),
                u.eff_strategy
            )
        END AS parts_wkb,
        u.theme,
        u.type,
        u.version,
        u.has_name,
        u.misc {u_h3_clause}
    FROM unnested_entities u
    LEFT JOIN distinct_cells c ON u.h3_cell = c.h3_cell
),
dumped AS (
    SELECT
        entity_id,
        cell_cnt,
        h3_cell,
        ST_GeomFromWKB(unnest(parts_wkb)) AS part_geom,
        theme,
        type,
        version,
        has_name,
        misc {raw_h3_clause}
    FROM intersected
    WHERE parts_wkb IS NOT NULL AND len(parts_wkb) > 0
),
numbered AS (
    SELECT
        entity_id,
        cell_cnt,
        h3_cell,
        row_number() OVER (PARTITION BY entity_id, h3_cell) AS part_idx,
        ST_Multi(part_geom)::GEOMETRY('EPSG:3812') AS geometry,
        theme,
        type,
        version,
        has_name,
        misc {raw_h3_clause}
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