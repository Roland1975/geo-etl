-- core/sql/build_entity_clipped_store/01_clip_and_dump.sql
-- VERSION ID: 02
-- [GLOBAL-ARC-10], [GLOBAL-ARC-22], [GLOBAL-ARC-23], [GLOBAL-ARC-37], [GLOBAL-ARC-49] & [REG-GEO-04] H3 Res 7 envelope pyramid pre-clipping & lockstep multipart dump.

WITH raw_multi_cells AS (
    SELECT
        id AS entity_id,
        len({target_h3_col}) AS cell_cnt,
        unnest(list_distinct({target_h3_col}))::BIGINT AS h3_cell
    FROM {prepped_expr}
    WHERE batch_id IN ({batch_ids_str}) AND len({target_h3_col}) > 1
),
distinct_cells AS (
    SELECT
        h3_cell,
        h3_to_parent_macro(h3_cell, {p7_res}) AS p7_cell,
        ST_Transform(ST_GeomFromText(h3_to_polygon_wkt(h3_cell)), 'OGC:CRS84', 'EPSG:3812', true) AS cell_geom_3812
    FROM (SELECT DISTINCT h3_cell FROM raw_multi_cells)
),
entity_p7_clusters AS (
    SELECT
        r.entity_id,
        r.cell_cnt,
        c.p7_cell,
        list(r.h3_cell) AS p7_h3_cells,
        ST_MakeEnvelope(
            MIN(ST_XMin(c.cell_geom_3812)) - 1.0,
            MIN(ST_YMin(c.cell_geom_3812)) - 1.0,
            MAX(ST_XMax(c.cell_geom_3812)) + 1.0,
            MAX(ST_YMax(c.cell_geom_3812)) + 1.0
        ) AS p7_env_3812
    FROM raw_multi_cells r
    JOIN distinct_cells c ON r.h3_cell = c.h3_cell
    GROUP BY r.entity_id, r.cell_cnt, c.p7_cell
),
p7_tiles AS MATERIALIZED (
    SELECT
        ep.entity_id,
        ep.cell_cnt,
        ep.p7_h3_cells,
        CASE
            WHEN ep.cell_cnt > {p7_preclip_min_cells} THEN ST_Intersection(src.geometry, ep.p7_env_3812)
            ELSE src.geometry
        END AS tile_geom,
        CASE
            WHEN '{strategy}' != 'mixed' THEN '{strategy}'
            WHEN ST_GeometryType(src.geometry) IN ('POLYGON', 'MULTIPOLYGON') THEN 'polygon'
            WHEN ST_GeometryType(src.geometry) IN ('LINESTRING', 'MULTILINESTRING') THEN 'line'
            ELSE 'point'
        END AS eff_strategy,
        src.theme, src.type, src.version, src.has_name, src.misc
    FROM entity_p7_clusters ep
    JOIN (
        SELECT id, geometry, theme, type, version, {has_name_in}, misc
        FROM {prepped_expr}
        WHERE batch_id IN ({batch_ids_str}) AND len({target_h3_col}) > 1
    ) src ON src.id = ep.entity_id
),
unnested_entities AS (
    SELECT
        entity_id,
        cell_cnt,
        unnest(p7_h3_cells)::BIGINT AS h3_cell,
        tile_geom AS geometry,
        eff_strategy,
        theme, type, version, has_name, misc {null_h3_clause}
    FROM p7_tiles
    WHERE tile_geom IS NOT NULL AND ST_IsEmpty(tile_geom) = FALSE
    UNION ALL
    SELECT
        id AS entity_id,
        1 AS cell_cnt,
        {target_h3_col}[1]::BIGINT AS h3_cell,
        geometry,
        CASE
            WHEN '{strategy}' != 'mixed' THEN '{strategy}'
            WHEN ST_GeometryType(geometry) IN ('POLYGON', 'MULTIPOLYGON') THEN 'polygon'
            WHEN ST_GeometryType(geometry) IN ('LINESTRING', 'MULTILINESTRING') THEN 'line'
            ELSE 'point'
        END AS eff_strategy,
        theme, type, version, {has_name_in}, misc {raw_h3_clause}
    FROM {prepped_expr}
    WHERE batch_id IN ({batch_ids_str}) AND len({target_h3_col}) = 1
),
v_clip_intersected AS (
    SELECT
        u.entity_id, u.cell_cnt, u.h3_cell,
        CASE
            WHEN u.cell_cnt = 1 THEN [ST_AsWKB(ST_Multi(u.geometry))]
            ELSE ST_ExtractMultiParts_UDF(ST_AsWKB(ST_Intersection(u.geometry, c.cell_geom_3812)), u.eff_strategy)
        END AS parts_wkb,
        u.theme, u.type, u.version, u.has_name, u.misc {u_h3_clause}
    FROM unnested_entities u
    LEFT JOIN distinct_cells c ON u.h3_cell = c.h3_cell
),
dumped AS (
    SELECT
        entity_id, cell_cnt, h3_cell,
        generate_subscripts(parts_wkb, 1) AS part_idx,
        ST_Multi(ST_GeomFromWKB(unnest(parts_wkb)))::GEOMETRY('EPSG:3812') AS geometry,
        theme, type, version, has_name, misc {raw_h3_clause}
    FROM v_clip_intersected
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
FROM dumped
