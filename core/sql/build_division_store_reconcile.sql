-- core/sql/build_division_store_reconcile.sql
-- VERSION ID: 01
-- [REG-DL-01], [GLOBAL-ARC-10] & [GLOBAL-ARC-37] Reconciles bilingual FR/NL divisions and EPSG:3812 contours.

CREATE OR REPLACE TEMP TABLE tmp_reconciled_divisions AS
WITH merged AS (
    SELECT
        COALESCE(a.division_id, n.division_id) AS division_id,
        COALESCE(n.parent_division_id, hl.parent_id) AS parent_division_id,
        COALESCE(NULLIF(a.subtype, ''), n.subtype) AS subtype,
        COALESCE(a.admin_level, n.admin_level) AS admin_level,
        COALESCE(NULLIF(a.country, ''), n.country) AS country,
        COALESCE(NULLIF(a.region, ''), n.region) AS region,
        COALESCE(NULLIF(a.name, ''), n.name) AS name,
        COALESCE(NULLIF(a.name_fr, ''), n.name_fr, NULLIF(a.name, ''), n.name) AS name_fr,
        COALESCE(NULLIF(a.name_nl, ''), n.name_nl, NULLIF(a.name, ''), n.name) AS name_nl,
        a.area_geom_wgs84,
        n.node_geom_wgs84,
        COALESCE(a.area_geom_wgs84, n.node_geom_wgs84) AS eff_geom_wgs84,
        CASE
            WHEN COALESCE(NULLIF(a.subtype, ''), n.subtype) IN ('country', 'dependency') THEN 1
            WHEN COALESCE(NULLIF(a.subtype, ''), n.subtype) IN ('region', 'macroregion') THEN 2
            WHEN COALESCE(NULLIF(a.subtype, ''), n.subtype) IN ('county', 'localadmin', 'macrocounty') THEN 3
            WHEN COALESCE(NULLIF(a.subtype, ''), n.subtype) IN ('locality', 'borough') THEN 4
            WHEN COALESCE(NULLIF(a.subtype, ''), n.subtype) IN ('neighborhood', 'microhood', 'macrohood') THEN 5
            ELSE 0
        END AS hierarchy_level
    FROM tmp_div_areas a
    FULL OUTER JOIN tmp_div_nodes n ON a.division_id = n.division_id
    LEFT JOIN tmp_hierarchy_links hl ON COALESCE(a.division_id, n.division_id) = hl.child_id
),
filtered AS (
    SELECT *
    FROM merged
    WHERE hierarchy_level BETWEEN 1 AND 5 AND eff_geom_wgs84 IS NOT NULL
)
SELECT
    f.division_id::VARCHAR AS division_id,
    COALESCE(
        f.parent_division_id,
        (
            SELECT p.division_id
            FROM filtered p
            WHERE p.hierarchy_level < f.hierarchy_level
              AND ST_Intersects(p.eff_geom_wgs84, f.eff_geom_wgs84)
            ORDER BY p.hierarchy_level DESC, ST_Area(p.eff_geom_wgs84) ASC, p.division_id ASC
            LIMIT 1
        ),
        (
            SELECT FIRST(p.division_id ORDER BY p.division_id)
            FROM filtered p
            WHERE p.hierarchy_level = f.hierarchy_level - 1
        )
    )::VARCHAR AS parent_division_id,
    f.hierarchy_level::INTEGER AS hierarchy_level,
    f.subtype::VARCHAR AS subtype,
    f.admin_level::INTEGER AS admin_level,
    f.country::VARCHAR AS country,
    f.region::VARCHAR AS region,
    f.name::VARCHAR AS name,
    f.name_fr::VARCHAR AS name_fr,
    f.name_nl::VARCHAR AS name_nl,
    CASE
        WHEN f.area_geom_wgs84 IS NOT NULL AND ST_IsEmpty(f.area_geom_wgs84) = FALSE
            THEN ST_Multi(ST_Transform(f.area_geom_wgs84, 'OGC:CRS84', 'EPSG:3812', true))::GEOMETRY('EPSG:3812')
        WHEN f.node_geom_wgs84 IS NOT NULL AND ST_GeometryType(f.node_geom_wgs84) IN ('POLYGON', 'MULTIPOLYGON')
            THEN ST_Multi(ST_Transform(f.node_geom_wgs84, 'OGC:CRS84', 'EPSG:3812', true))::GEOMETRY('EPSG:3812')
        ELSE ST_Multi(
            ST_Buffer(ST_Transform(f.node_geom_wgs84, 'OGC:CRS84', 'EPSG:3812', true), {point_fallback_buffer_m})
        )::GEOMETRY('EPSG:3812')
    END AS geometry,
    CASE
        WHEN f.area_geom_wgs84 IS NOT NULL AND ST_IsEmpty(f.area_geom_wgs84) = FALSE
            THEN ST_AsWKB(ST_Intersection(f.area_geom_wgs84, ST_GeomFromText('{bbox_wkt}')))
        ELSE ST_AsWKB(f.node_geom_wgs84)
    END AS geom_wkb_wgs84
FROM filtered f;