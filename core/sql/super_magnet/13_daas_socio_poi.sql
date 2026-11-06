-- core/sql/super_magnet/13_daas_socio_poi.sql
-- VERSION ID: 01
-- [REG-SUPER-01] Computes Socio-Economic POI Entropy, Brand Affluence, and Ring-3 Spatial Gradient.

CREATE OR REPLACE TEMP TABLE tmp_daas_socio_res9 AS
WITH poi_chains AS (
    SELECT LOWER(COALESCE(NULLIF(TRIM(brand_name), ''), NULLIF(TRIM(name_fr), ''), '')) AS clean_label, COUNT(*) AS occ_cnt
    FROM tmp_poi_magnet_links GROUP BY 1
),
poi_scored AS (
    SELECT p.h3_res9, p.primary_cat, p.secondary_cat, COALESCE(c.occ_cnt, 1) >= {min_chain_occurrences} OR p.brand_name IS NOT NULL AS is_chain,
        CASE WHEN {premium_cond_sql} THEN {score_premium} WHEN {discount_cond_sql} THEN {score_discount} ELSE {score_neutral} END AS brand_score
    FROM tmp_poi_magnet_links p LEFT JOIN poi_chains c ON LOWER(COALESCE(NULLIF(TRIM(p.brand_name), ''), NULLIF(TRIM(p.name_fr), ''), '')) = c.clean_label
),
cat_probs AS (
    SELECT h3_res9, primary_cat, COUNT(*)::DOUBLE / SUM(COUNT(*)) OVER (PARTITION BY h3_res9) AS prob
    FROM poi_scored GROUP BY h3_res9, primary_cat
),
entropy_r9 AS (
    SELECT h3_res9, ROUND(LEAST(1.0, -SUM(prob * LN(GREATEST(prob, 1e-9))) / LN(10.0)), 4) AS poi_shannon_entropy
    FROM cat_probs GROUP BY h3_res9
),
agg_r9 AS (
    SELECT h3_res9, COUNT(*) AS n_p,
        ROUND(AVG(CASE WHEN NOT is_chain THEN 1.0 ELSE 0.0 END), 4) AS independent_poi_ratio,
        ROUND(AVG(brand_score), 2) AS affluence_brand_score,
        ROUND(COALESCE(COUNT(*) FILTER (WHERE primary_cat IN ('cafe', 'bakery', 'convenience_store', 'food_and_beverage_store', 'pharmacy'))::DOUBLE / NULLIF(COUNT(*) FILTER (WHERE primary_cat IN ('cafe', 'bakery', 'convenience_store', 'food_and_beverage_store', 'pharmacy', 'bar', 'fast_food_restaurant')), 0), 0.5), 4) AS day_vs_night_ratio,
        ROUND(COALESCE(COUNT(*) FILTER (WHERE primary_cat IN ('doctors_office', 'dental_clinic', 'specialized_health_care', 'vision_or_eye_care_clinic', 'pediatric_clinic'))::DOUBLE / NULLIF(COUNT(*) FILTER (WHERE primary_cat IN ('doctors_office', 'dental_clinic', 'specialized_health_care', 'vision_or_eye_care_clinic', 'pediatric_clinic', 'pharmacy', 'hospital', 'health_care')), 0), 0.0), 4) AS med_specialist_ratio,
        ROUND(LEAST(1.0, COUNT(*)::DOUBLE / 8.0), 4) AS conf_socio_poi
    FROM poi_scored GROUP BY h3_res9
)
SELECT a.*, COALESCE(e.poi_shannon_entropy, 0.0)::DOUBLE AS poi_shannon_entropy FROM agg_r9 a LEFT JOIN entropy_r9 e ON a.h3_res9 = e.h3_res9;

CREATE OR REPLACE TEMP TABLE tmp_daas_grad_res9 AS
WITH r9_ring3 AS (SELECT h3_res9, unnest(h3_grid_disk_udf(h3_res9, 3))::BIGINT AS nb_r9 FROM (SELECT DISTINCT h3_res9 FROM tmp_road_magnets WHERE h3_res9 > 0))
SELECT r.h3_res9, ROUND(COALESCE(STDDEV_POP(COALESCE(m.floor_area_ratio_3d, 0.0)), 0.0), 4)::DOUBLE AS local_gradient_k3
FROM r9_ring3 r LEFT JOIN tmp_daas_morpho_res9 m ON r.nb_r9 = m.h3_res9 GROUP BY r.h3_res9;
