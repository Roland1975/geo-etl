-- core/sql/build_division_store/01_nodes_and_links.sql
-- VERSION ID: 01
-- [REG-DL-01] Extracts division nodes and parent-child hierarchy links within TOI.

CREATE OR REPLACE TEMP TABLE tmp_div_nodes AS
SELECT
    id AS division_id,
    COALESCE(
        NULLIF(CAST(misc.parent_division_id AS VARCHAR), ''),
        CASE
            WHEN misc.hierarchy IS NOT NULL AND len(misc.hierarchy) >= 2
                THEN misc.hierarchy[len(misc.hierarchy) - 1].division_id
            ELSE NULL
        END
    ) AS parent_division_id,
    CAST(misc.subtype AS VARCHAR) AS subtype,
    CAST(misc.admin_level AS INTEGER) AS admin_level,
    CAST(misc.country AS VARCHAR) AS country,
    CAST(misc.region AS VARCHAR) AS region,
    CAST(misc.name AS VARCHAR) AS name,
    CAST(misc.name_fr AS VARCHAR) AS name_fr,
    CAST(misc.name_nl AS VARCHAR) AS name_nl,
    geometry AS node_geom_wgs84
FROM {div_expr}
WHERE id IN (SELECT division_id FROM tmp_div_areas)
   OR (geometry IS NOT NULL AND {bbox_cond});

CREATE OR REPLACE TEMP TABLE tmp_hierarchy_links AS
WITH raw_h AS (
    SELECT misc.hierarchy AS h, generate_subscripts(misc.hierarchy, 1) AS idx
    FROM {div_expr}
    WHERE misc.hierarchy IS NOT NULL AND len(misc.hierarchy) >= 2
)
SELECT
    h[idx].division_id::VARCHAR AS child_id,
    FIRST(h[idx - 1].division_id::VARCHAR) AS parent_id
FROM raw_h
WHERE idx > 1 AND h[idx].division_id IS NOT NULL AND h[idx - 1].division_id IS NOT NULL
GROUP BY 1;
