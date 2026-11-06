-- core/sql/build_division_store/03_reconcile_contours.sql
-- VERSION ID: 01
-- [REG-DL-01], [GLOBAL-ARC-10] & [GLOBAL-ARC-37] Spatial parent fallback and EPSG:3812 contour projection.

CREATE OR REPLACE TEMP TABLE tmp_reconciled_divisions AS
SELECT
    f.division_id::VARCHAR AS division_id,
    COALESCE(
        f.parent_division_id,
        (
            SELECT p.division_id FROM v_div_filtered p
            WHERE p.hierarchy_level < f.hierarchy_level AND ST_Intersects(p.eff_geom_wgs84, f.eff_geom_wgs84)
            ORDER BY p.hierarchy_level DESC, ST_Area(p.eff_geom_wgs84) ASC, p.division_id ASC LIMIT 1
        ),
        (
            SELECT FIRST(p.division_id ORDER BY p.division_id) FROM v_div_filtered p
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
FROM v_div_filtered f;
