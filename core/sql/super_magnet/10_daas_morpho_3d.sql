-- core/sql/super_magnet/10_daas_morpho_3d.sql
-- VERSION ID: 01
-- [REG-SUPER-01] & [GLOBAL-ARC-25] 4-Tier 3D Building Height/Floor Cascade and H3 Res 9 Morphology.

CREATE OR REPLACE TEMP TABLE tmp_bld_3d_enriched AS
WITH poi_imp AS (
    SELECT building_id, FIRST(primary_cat) AS top_poi_cat, COUNT(*) AS n_pois_in_bld
    FROM tmp_poi_magnet_links WHERE building_id IS NOT NULL GROUP BY building_id
),
base_3d AS (
    SELECT b.entity_id, b.has_name, b.name_fr, b.name_nl, b.h3_r9, b.area_2d_m2,
        CASE WHEN b.raw_subtype NOT IN ('unclassified', '<NULL>', '') THEN b.raw_subtype
             WHEN pi.top_poi_cat IS NOT NULL AND COALESCE(bs.bosa_total_addrs, 0) = 0 THEN 'commercial'
             WHEN COALESCE(bs.bosa_total_addrs, 0) > 0 THEN 'residential' ELSE 'unclassified' END AS primary_cat,
        CASE WHEN b.raw_class NOT IN ('unclassified', '<NULL>', '') THEN b.raw_class
             WHEN COALESCE(bs.bosa_units_cnt, 0) >= 3 THEN 'apartments'
             WHEN COALESCE(bs.bosa_total_addrs, 0) > 0 THEN 'house' ELSE 'unclassified' END AS secondary_cat,
        COALESCE(bs.bosa_total_addrs, 0) AS n_addrs, COALESCE(bs.bosa_units_cnt, 0) AS n_units,
        bs.bosa_street_fr, bs.bosa_street_nl, bs.bosa_number, bs.bosa_postcode, bs.bosa_magnet_ids,
        CASE WHEN b.raw_floors IS NOT NULL AND b.raw_floors >= 1 THEN b.raw_floors::DOUBLE
             WHEN b.raw_height_m IS NOT NULL AND b.raw_height_m >= 2.5 THEN GREATEST(1.0, ROUND(b.raw_height_m / {default_floor_height_m}, 1))
             WHEN bs.bosa_floor_hint IS NOT NULL THEN GREATEST(bs.bosa_floor_hint::DOUBLE, CEIL((bs.bosa_units_cnt * {gross_area_per_unit_m2}) / GREATEST(b.area_2d_m2, 35.0)))
             WHEN COALESCE(bs.bosa_units_cnt, 0) >= 2 THEN GREATEST(2.0, LEAST(18.0, CEIL((bs.bosa_units_cnt * {gross_area_per_unit_m2}) / GREATEST(b.area_2d_m2, 40.0))))
             WHEN b.area_2d_m2 >= 25.0 THEN 2.0 ELSE 1.0 END AS est_floors,
        CASE WHEN b.raw_height_m IS NOT NULL OR b.raw_floors IS NOT NULL THEN 1.0
             WHEN bs.bosa_floor_hint IS NOT NULL OR COALESCE(bs.bosa_units_cnt, 0) >= 2 THEN 0.85 ELSE 0.55 END AS bld_3d_conf
    FROM tmp_master_buildings b LEFT JOIN tmp_bld_bosa_stats bs ON b.entity_id = bs.building_id LEFT JOIN poi_imp pi ON b.entity_id = pi.building_id
)
SELECT *, ROUND(est_floors * {default_floor_height_m}, 2)::DOUBLE AS est_height_m, (area_2d_m2 * est_floors)::DOUBLE AS vol_3d_m2 FROM base_3d;

CREATE OR REPLACE TEMP TABLE tmp_daas_morpho_res9 AS
SELECT h3_r9 AS h3_res9,
    LEAST(1.0, ROUND(SUM(area_2d_m2) / {h3_res9_avg_area_m2}, 4))::DOUBLE AS built_coverage_2d,
    ROUND(SUM(vol_3d_m2) / {h3_res9_avg_area_m2}, 4)::DOUBLE AS floor_area_ratio_3d,
    ROUND(COALESCE(STDDEV_POP(est_height_m) / NULLIF(AVG(est_height_m), 0.0), 0.0), 4)::DOUBLE AS height_harmony_cv,
    ROUND(COALESCE(SUM(vol_3d_m2) FILTER (WHERE primary_cat = 'residential') / NULLIF(SUM(vol_3d_m2), 0.0), 0.0), 4)::DOUBLE AS residential_purity_3d,
    ROUND(AVG(bld_3d_conf), 4)::DOUBLE AS conf_3d_morpho
FROM tmp_bld_3d_enriched GROUP BY h3_r9;
