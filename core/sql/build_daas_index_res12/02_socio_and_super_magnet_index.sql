-- core/sql/build_daas_index_res12/02_socio_and_super_magnet_index.sql
-- VERSION ID: 04
-- [REG-SUPER-01], [REG-SUPER-02], [GLOBAL-ARC-36] & [GLOBAL-ARC-50] Commercial brand scoring, H3_RES10_RING3 socio-POI & 63-column super_magnet_index.

CREATE OR REPLACE TEMP TABLE tmp_poi_brands_classified AS
WITH poi_chains AS (
    SELECT clean_label, COUNT(*) AS occ_cnt FROM tmp_daas_pois WHERE clean_label != '' GROUP BY 1
),
active_brands AS (
    SELECT LOWER(TRIM(brand_pattern)) AS pat, LOWER(TRIM(affluence_tier)) AS tier,
        TRY_CAST(affluence_score AS DOUBLE) AS score, COALESCE(TRY_CAST(gravity_weight AS DOUBLE), 1.0) AS gw,
        TRIM(fallback_basic_category) AS fb_bc, (LOWER(TRIM(COALESCE(requires_brand_or_exact, 'false'))) = 'true') AS req_exact
    FROM tmp_cfg_brands_affluence
    WHERE LOWER(TRIM(enabled)) = 'true' AND TRIM(brand_pattern) != '<DEFAULT_NEUTRAL>'
),
matched AS (
    SELECT p.entity_id,
        FIRST(b.tier ORDER BY length(b.pat) DESC, b.score DESC) AS matched_tier,
        FIRST(b.score ORDER BY length(b.pat) DESC, b.score DESC) AS matched_score,
        FIRST(b.gw ORDER BY length(b.pat) DESC, b.score DESC) AS matched_gw
    FROM tmp_daas_pois p
    JOIN active_brands b ON p.clean_label != ''
      AND regexp_matches(p.clean_label, '(^|[^a-z0-9à-ÿ])' || regexp_replace(b.pat, '([.+*?^$()\[\]{}|\\])', '\\\1', 'g') || '($|[^a-z0-9à-ÿ])')
      AND (NOT b.req_exact OR p.has_explicit_brand OR p.clean_label = b.pat OR p.primary_cat = b.fb_bc)
    GROUP BY 1
)
SELECT
    p.entity_id,
    p.h3_res9,
    CASE WHEN p.h3_res10 > 0 THEN p.h3_res10 WHEN p.h3_res9 > 0 THEN h3_to_children_udf(p.h3_res9, 10)[1]::BIGINT ELSE 0::BIGINT END AS h3_res10,
    p.primary_cat,
    p.secondary_cat,
    p.brand_label,
    p.clean_label,
    (p.has_explicit_brand OR m.matched_tier IN ('premium', 'discount') OR COALESCE(c.occ_cnt, 1) >= {min_chain_occurrences})::BOOLEAN AS is_chain,
    COALESCE(m.matched_tier, 'neutral')::VARCHAR AS affluence_tier,
    COALESCE(m.matched_score, {score_neutral})::DOUBLE AS brand_score,
    COALESCE(m.matched_gw, 1.0)::DOUBLE AS gravity_weight
FROM tmp_daas_pois p
LEFT JOIN poi_chains c ON p.clean_label = c.clean_label
LEFT JOIN matched m ON p.entity_id = m.entity_id
WHERE p.h3_res9 > 0;

CREATE OR REPLACE TEMP TABLE tmp_daas_socio_res9 AS
WITH active_c10 AS (SELECT DISTINCT h3_res10 FROM tmp_road_magnets WHERE h3_res10 > 0),
ring3_r10_pois AS (
    SELECT r.h3_res10 AS center_res10, p.*
    FROM (SELECT h3_res10, unnest(h3_grid_disk_udf(h3_res10, 3))::BIGINT AS r10_nbr FROM active_c10) r
    JOIN tmp_poi_brands_classified p ON r.r10_nbr = p.h3_res10
),
cat_probs AS (
    SELECT center_res10, primary_cat, COUNT(*)::DOUBLE / SUM(COUNT(*)) OVER (PARTITION BY center_res10) AS p_cat
    FROM ring3_r10_pois GROUP BY 1, 2
),
entropy_r10 AS (
    SELECT center_res10 AS h3_res10, ROUND(-SUM(p_cat * LN(GREATEST(p_cat, 1e-9))), 4) AS poi_shannon_entropy
    FROM cat_probs GROUP BY 1
),
agg_r10 AS (
    SELECT
        center_res10 AS h3_res10,
        ROUND(COUNT(*) FILTER (WHERE NOT is_chain) * 1.0 / NULLIF(COUNT(*), 0), 4) AS independent_poi_ratio,
        ROUND(COALESCE(AVG(brand_score), {score_neutral}), 2) AS affluence_brand_score,
        ROUND(COALESCE(COUNT(*) FILTER (WHERE primary_cat IN ('cafe', 'coffee_shop', 'casual_eatery', 'convenience_store', 'food_and_beverage_store', 'pharmacy', 'pharmacy_and_drug_store'))::DOUBLE / NULLIF(COUNT(*) FILTER (WHERE primary_cat IN ('cafe', 'coffee_shop', 'casual_eatery', 'convenience_store', 'food_and_beverage_store', 'pharmacy', 'pharmacy_and_drug_store', 'bar', 'fast_food_restaurant')), 0), 0.5), 4) AS day_vs_night_ratio,
        ROUND(COALESCE(COUNT(*) FILTER (WHERE primary_cat IN ('dental_clinic', 'specialized_health_care', 'vision_or_eye_care_clinic', 'pediatric_clinic', 'physical_medicine_and_rehabilitation', 'physical_therapy', 'behavioral_or_mental_health_clinic') OR secondary_cat IN ('dental_clinic', 'specialized_health_care', 'vision_or_eye_care_clinic', 'pediatric_clinic', 'physical_medicine_and_rehabilitation', 'physical_therapy', 'behavioral_or_mental_health_clinic'))::DOUBLE / NULLIF(COUNT(*) FILTER (WHERE primary_cat IN ('doctors_office', 'primary_care_or_general_clinic', 'family_practice', 'pharmacy', 'pharmacy_and_drug_store', 'hospital', 'health_care', 'outpatient_care_facility', 'urgent_care_clinic', 'diagnostics_imaging_or_lab_service', 'dental_clinic', 'specialized_health_care', 'vision_or_eye_care_clinic', 'pediatric_clinic', 'physical_medicine_and_rehabilitation', 'physical_therapy', 'behavioral_or_mental_health_clinic') OR secondary_cat IN ('doctors_office', 'primary_care_or_general_clinic', 'family_practice', 'pharmacy', 'pharmacy_and_drug_store', 'hospital', 'health_care', 'outpatient_care_facility', 'urgent_care_clinic', 'diagnostics_imaging_or_lab_service', 'dental_clinic', 'specialized_health_care', 'vision_or_eye_care_clinic', 'pediatric_clinic', 'physical_medicine_and_rehabilitation', 'physical_therapy', 'behavioral_or_mental_health_clinic')), 0), 0.0), 4) AS med_specialist_ratio,
        ROUND(1.0 - EXP(-COUNT(*)::DOUBLE / 10.0), 4) AS conf_socio_poi
    FROM ring3_r10_pois GROUP BY 1
),
combined AS (
    SELECT a.h3_res10, h3_to_parent_macro(a.h3_res10, 9)::BIGINT AS h3_res9,
        COALESCE(e.poi_shannon_entropy, 0.0)::DOUBLE AS poi_shannon_entropy, COALESCE(s.independent_poi_ratio, 0.0)::DOUBLE AS independent_poi_ratio,
        COALESCE(s.affluence_brand_score, {score_neutral})::DOUBLE AS affluence_brand_score, COALESCE(s.day_vs_night_ratio, 0.5)::DOUBLE AS day_vs_night_ratio,
        COALESCE(s.med_specialist_ratio, 0.0)::DOUBLE AS med_specialist_ratio, COALESCE(s.conf_socio_poi, 0.0)::DOUBLE AS conf_socio_poi
    FROM active_c10 a LEFT JOIN entropy_r10 e ON a.h3_res10 = e.h3_res10 LEFT JOIN agg_r10 s ON a.h3_res10 = s.h3_res10
),
r9_scores AS (SELECT h3_res9, AVG(affluence_brand_score) AS r9_score FROM combined WHERE h3_res9 > 0 GROUP BY 1),
ring3_grad AS (
    SELECT c1.h3_res9, ROUND(c1.r9_score - AVG(c2.r9_score), 2)::DOUBLE AS local_gradient_k3
    FROM r9_scores c1
    JOIN (SELECT h3_res9, unnest(h3_grid_disk_udf(h3_res9, 3))::BIGINT AS r9_k3 FROM r9_scores) k3 ON c1.h3_res9 = k3.h3_res9
    JOIN r9_scores c2 ON k3.r9_k3 = c2.h3_res9 WHERE k3.r9_k3 != c1.h3_res9 GROUP BY 1, c1.r9_score
)
SELECT c.*, COALESCE(g.local_gradient_k3, 0.0)::DOUBLE AS local_gradient_k3
FROM combined c LEFT JOIN ring3_grad g ON c.h3_res9 = g.h3_res9;

CREATE OR REPLACE TABLE {out_magnet_index_table} AS
SELECT
    m.magnet_id::VARCHAR AS magnet_id, m.h3_res12::BIGINT AS h3_res12, m.h3_res11::BIGINT AS h3_res11, m.h3_res10::BIGINT AS h3_res10, m.h3_res9::BIGINT AS h3_res9, m.h3_res8::BIGINT AS h3_res8,
    m.anchor_res11_h3_res12::BIGINT AS anchor_res11_h3_res12, m.anchor_res9_h3_res12::BIGINT AS anchor_res9_h3_res12, COALESCE(m.div_hash_id, st.div_hash_id, 0)::BIGINT AS div_hash_id,
    m.segment_id::VARCHAR AS segment_id, m.crossroad_segments_cnt::SMALLINT AS crossroad_segments_cnt, m.road_class::VARCHAR AS road_class, m.road_subclass::VARCHAR AS road_subclass,
    m.max_speed_kmh::SMALLINT AS max_speed_kmh, m.is_cobblestone_seg::BOOLEAN AS is_cobblestone_seg,
    st.postcode::VARCHAR AS postcode, COALESCE(m.street_fr, st.street_fr)::VARCHAR AS street_fr, COALESCE(m.street_nl, st.street_nl)::VARCHAR AS street_nl,
    COALESCE(NULLIF(m.street_norm_fr, ''), st.street_norm_fr)::VARCHAR AS street_norm_fr, COALESCE(NULLIF(m.street_norm_nl, ''), st.street_norm_nl)::VARCHAR AS street_norm_nl,
    COALESCE(st.house_numbers, []::VARCHAR[])::VARCHAR[] AS house_numbers, COALESCE(st.has_bosa_address, FALSE)::BOOLEAN AS has_bosa_address,
    COALESCE(st.n_buildings, 0)::SMALLINT AS n_buildings, COALESCE(st.n_house_numbers, 0)::SMALLINT AS n_house_numbers, COALESCE(st.n_bosa_units, 0)::SMALLINT AS n_bosa_units, COALESCE(st.n_addresses, 0)::SMALLINT AS n_addresses,
    COALESCE(st.verticality_ratio, 1.0)::DOUBLE AS verticality_ratio,
    COALESCE(st.n_pois, 0)::SMALLINT AS n_pois, COALESCE(st.n_land_uses, 0)::SMALLINT AS n_land_uses, COALESCE(st.n_stops, 0)::SMALLINT AS n_stops, COALESCE(st.n_routes, 0)::SMALLINT AS n_routes,
    COALESCE(st.has_tram, FALSE)::BOOLEAN AS has_tram, COALESCE(st.has_bus, FALSE)::BOOLEAN AS has_bus,
    COALESCE(mo.built_coverage_2d, 0.0)::DOUBLE AS built_coverage_2d, COALESCE(mo.floor_area_ratio_3d, 0.0)::DOUBLE AS floor_area_ratio_3d, COALESCE(mo.height_harmony_cv, 0.0)::DOUBLE AS height_harmony_cv,
    CASE WHEN COALESCE(mo.residential_purity_3d, 0.0) > 0.0 THEN mo.residential_purity_3d WHEN COALESCE(st.n_bosa_units, 0) > 0 THEN ROUND(LEAST(1.0, st.n_bosa_units::DOUBLE / GREATEST(st.n_addresses, st.n_bosa_units, 1)), 4) ELSE 0.0 END::DOUBLE AS residential_purity_3d,
    COALESCE(rc.calm_street_ratio, {fb_calm})::DOUBLE AS calm_street_ratio, COALESCE(rc.traffic_stress_index, {fb_stress})::DOUBLE AS traffic_stress_index, COALESCE(rc.dead_end_node_ratio, 0.0)::DOUBLE AS dead_end_node_ratio, COALESCE(rc.cobblestone_ratio, 0.0)::DOUBLE AS cobblestone_ratio, COALESCE(rc.true_canopy_ratio, 0.0)::DOUBLE AS true_canopy_ratio,
    COALESCE(nu.dist_motorway_track_m, {fb_mw})::DOUBLE AS dist_motorway_track_m, COALESCE(nu.dist_primary_track_m, {fb_pr})::DOUBLE AS dist_primary_track_m, COALESCE(nu.dist_rail_track_m, {fb_rl})::DOUBLE AS dist_rail_track_m, COALESCE(nu.dist_tram_track_m, {fb_tr})::DOUBLE AS dist_tram_track_m, COALESCE(nu.dist_bus_route_m, {fb_bu})::DOUBLE AS dist_bus_route_m,
    COALESCE(nu.dist_industrial_m, {fb_in})::DOUBLE AS dist_industrial_m, COALESCE(nu.dist_nightlife_m, {fb_nl})::DOUBLE AS dist_nightlife_m, COALESCE(nu.dist_park_perim_m, {fb_pk})::DOUBLE AS dist_park_perim_m, COALESCE(nu.dist_campus_perim_m, {fb_cp})::DOUBLE AS dist_campus_perim_m, COALESCE(nu.dist_aerodrome_perim_m, {fb_ae})::DOUBLE AS dist_aerodrome_perim_m,
    COALESCE(so.poi_shannon_entropy, 0.0)::DOUBLE AS poi_shannon_entropy, COALESCE(so.independent_poi_ratio, 0.0)::DOUBLE AS independent_poi_ratio, COALESCE(so.affluence_brand_score, {score_neutral})::DOUBLE AS affluence_brand_score, COALESCE(so.day_vs_night_ratio, 0.5)::DOUBLE AS day_vs_night_ratio, COALESCE(so.med_specialist_ratio, 0.0)::DOUBLE AS med_specialist_ratio, COALESCE(so.local_gradient_k3, 0.0)::DOUBLE AS local_gradient_k3,
    COALESCE(mo.conf_3d_morpho, {fb_conf_morpho})::DOUBLE AS conf_3d_morpho, COALESCE(rc.conf_road_attrs, {fb_conf_road})::DOUBLE AS conf_road_attrs, COALESCE(so.conf_socio_poi, 0.0)::DOUBLE AS conf_socio_poi,
    ROUND((COALESCE(mo.conf_3d_morpho, {fb_conf_morpho}) + COALESCE(rc.conf_road_attrs, {fb_conf_road}) + COALESCE(so.conf_socio_poi, 0.0)) / 3.0, 4)::DOUBLE AS daas_confidence_score,
    ST_Multi(m.pt_0d_3812)::GEOMETRY('EPSG:3812') AS geometry
FROM tmp_road_magnets m
LEFT JOIN tmp_magnet_bosa_stats st ON m.h3_res12 = st.h3_res12
LEFT JOIN tmp_daas_morpho_res9 mo ON m.h3_res9 = mo.h3_res9
LEFT JOIN tmp_daas_road_canopy_res9 rc ON m.h3_res9 = rc.h3_res9
LEFT JOIN tmp_magnet_nuisances nu ON m.h3_res12 = nu.h3_res12
LEFT JOIN tmp_daas_socio_res9 so ON m.h3_res10 = so.h3_res10
ORDER BY m.h3_res12 ASC;
