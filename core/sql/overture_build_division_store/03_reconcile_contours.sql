-- core/sql/overture_build_division_store/03_reconcile_contours.sql
-- [REG-DL-01], [REG-DL-02], [REG-DL-03], [GLOBAL-ARC-10] & [GLOBAL-ARC-37] Reconciles L1..L5 contours & country envelopes in {metric_crs}.

CREATE OR REPLACE TEMP TABLE tmp_reconciled_divisions AS
SELECT
    f.division_id::VARCHAR AS division_id,
    CASE
        WHEN f.hierarchy_level = 1 THEN NULL
        ELSE COALESCE(
            (SELECT p.division_id FROM v_ov_div_filtered AS p WHERE p.division_id = f.parent_division_id AND p.division_id != f.division_id AND (p.hierarchy_level < f.hierarchy_level OR (f.hierarchy_level = 5 AND p.hierarchy_level = 5)) LIMIT 1),
            (SELECT p.division_id FROM v_ov_div_filtered AS p WHERE f.hierarchy_level = 5 AND p.division_id = f.ancestor_locality_id AND p.hierarchy_level = 4 LIMIT 1),
            (SELECT p.division_id FROM v_ov_div_filtered AS p WHERE f.hierarchy_level = 5 AND p.hierarchy_level = 4 AND ST_Intersects(p.eff_geom_wgs84, f.eff_geom_wgs84) ORDER BY (p.country != f.country) ASC, ST_Area(p.eff_geom_wgs84) ASC, p.division_id ASC LIMIT 1),
            (SELECT p.division_id FROM v_ov_div_filtered AS p WHERE p.division_id = f.ancestor_county_id AND p.hierarchy_level < f.hierarchy_level LIMIT 1),
            (SELECT p.division_id FROM v_ov_div_filtered AS p WHERE p.division_id = f.ancestor_localadmin_id AND p.hierarchy_level < f.hierarchy_level LIMIT 1),
            (SELECT p.division_id FROM v_ov_div_filtered AS p WHERE p.division_id = f.ancestor_region_id AND p.hierarchy_level < f.hierarchy_level LIMIT 1),
            (SELECT p.division_id FROM v_ov_div_filtered AS p WHERE p.division_id = f.ancestor_country_id AND p.hierarchy_level < f.hierarchy_level LIMIT 1),
            (SELECT p.division_id FROM v_ov_div_filtered AS p WHERE p.hierarchy_level < f.hierarchy_level AND ST_Intersects(p.eff_geom_wgs84, f.eff_geom_wgs84) ORDER BY (p.country != f.country) ASC, p.hierarchy_level DESC, ST_Area(p.eff_geom_wgs84) ASC, p.division_id ASC LIMIT 1),
            (SELECT FIRST(p.division_id ORDER BY (p.country != f.country) ASC, p.hierarchy_level DESC, p.division_id ASC) FROM v_ov_div_filtered AS p WHERE p.hierarchy_level < f.hierarchy_level)
        )
    END::VARCHAR AS parent_division_id,
    f.hierarchy_level::INTEGER AS hierarchy_level,
    f.subtype::VARCHAR AS subtype,
    f.admin_level::INTEGER AS admin_level,
    f.country::VARCHAR AS country,
    f.region::VARCHAR AS region,
    f.language_zone::VARCHAR AS language_zone,
    f.name::VARCHAR AS name,
    f.name_fr::VARCHAR AS name_fr,
    f.name_nl::VARCHAR AS name_nl,
    f.name_de::VARCHAR AS name_de,
    f.name_lb::VARCHAR AS name_lb,
    f.name_local::VARCHAR AS name_local,
    f.local_type::VARCHAR AS local_type,
    f.has_area_poly::BOOLEAN AS has_area_poly,
    f.parent_subtype::VARCHAR AS parent_subtype,
    f.rule_id::VARCHAR AS rule_id,
    f.rule_buffer_m::DOUBLE AS applied_buffer_m,
    CASE
        WHEN f.area_geom_wgs84 IS NOT NULL AND ST_IsEmpty(f.area_geom_wgs84) = FALSE
            THEN ST_Multi(ST_Transform(f.area_geom_wgs84, 'OGC:CRS84', '{metric_crs}', true))::GEOMETRY('{metric_crs}')
        WHEN f.node_geom_wgs84 IS NOT NULL AND ST_GeometryType(f.node_geom_wgs84) IN ('MULTIPOLYGON', 'POLYGON')
            THEN ST_Multi(ST_Transform(f.node_geom_wgs84, 'OGC:CRS84', '{metric_crs}', true))::GEOMETRY('{metric_crs}')
        ELSE ST_Multi(ST_Buffer(ST_Transform(f.eff_geom_wgs84, 'OGC:CRS84', '{metric_crs}', true), f.rule_buffer_m))::GEOMETRY('{metric_crs}')
    END AS geometry,
    CASE
        WHEN f.area_geom_wgs84 IS NOT NULL AND ST_IsEmpty(f.area_geom_wgs84) = FALSE
            THEN ST_AsWKB(ST_Intersection(f.area_geom_wgs84, ST_GeomFromText('{dataset_bbox_wkt}')))
        WHEN f.node_geom_wgs84 IS NOT NULL AND ST_GeometryType(f.node_geom_wgs84) IN ('MULTIPOLYGON', 'POLYGON')
            THEN ST_AsWKB(ST_Intersection(f.node_geom_wgs84, ST_GeomFromText('{dataset_bbox_wkt}')))
        ELSE ST_AsWKB(ST_Multi(ST_Intersection(
            ST_Transform(ST_Buffer(ST_Transform(f.eff_geom_wgs84, 'OGC:CRS84', '{metric_crs}', true), f.rule_buffer_m), '{metric_crs}', 'OGC:CRS84', true),
            ST_GeomFromText('{dataset_bbox_wkt}')
        )))
    END AS geom_wkb_wgs84
FROM v_ov_div_filtered AS f;

CREATE OR REPLACE TEMP TABLE tmp_country_envelopes AS
SELECT
    UPPER(TRIM(a.country))::VARCHAR AS country_iso2,
    MIN(a.division_id)::VARCHAR AS division_id,
    (ST_Area(ST_Multi(ST_Transform(ST_Union_Agg(a.area_geom_wgs84), 'OGC:CRS84', '{metric_crs}', true))) / 1000000.0)::DOUBLE AS area_km2,
    ST_Multi(ST_Transform(ST_Union_Agg(a.area_geom_wgs84), 'OGC:CRS84', '{metric_crs}', true))::GEOMETRY('{metric_crs}') AS geometry
FROM tmp_div_areas AS a
WHERE LOWER(TRIM(COALESCE(a.subtype, ''))) = 'country'
  AND NULLIF(TRIM(a.country), '') IS NOT NULL
  AND a.area_geom_wgs84 IS NOT NULL
  AND ST_IsEmpty(a.area_geom_wgs84) = FALSE
GROUP BY 1
ORDER BY 1 ASC;
