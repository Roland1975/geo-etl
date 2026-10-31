-- core/sql/entity_clipped_store/01_intersect_view.sql
-- VERSION ID: 01
-- [GLOBAL-ARC-10], [GLOBAL-ARC-22] & [REG-GEO-04] Unnests multi-cell entities and intersects against H3 boundaries.

CREATE OR REPLACE TEMP VIEW v_clip_intersected AS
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
        theme, type, version, {has_name_in}, misc {raw_h3_clause}
    FROM {prepped_expr}
    WHERE batch_id IN ({batch_ids_str})
),
distinct_cells AS (
    SELECT DISTINCT
        h3_cell,
        ST_Transform(ST_GeomFromText(h3_to_polygon_wkt(h3_cell)), 'OGC:CRS84', 'EPSG:3812', true) AS cell_geom_3812
    FROM unnested_entities
    WHERE cell_cnt > 1
)
SELECT
    u.entity_id, u.cell_cnt, u.h3_cell,
    CASE
        WHEN u.cell_cnt = 1 THEN [ST_AsWKB(ST_Multi(u.geometry))]
        ELSE ST_ExtractMultiParts_UDF(ST_AsWKB(ST_Intersection(u.geometry, c.cell_geom_3812)), u.eff_strategy)
    END AS parts_wkb,
    u.theme, u.type, u.version, u.has_name, u.misc {u_h3_clause}
FROM unnested_entities u
LEFT JOIN distinct_cells c ON u.h3_cell = c.h3_cell;