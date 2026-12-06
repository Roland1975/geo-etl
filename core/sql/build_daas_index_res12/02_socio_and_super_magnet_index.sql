-- core/sql/build_daas_index_res12/02_socio_and_super_magnet_index.sql
-- [REG-SUPER-01], [REG-SUPER-02], [GLOBAL-ARC-36] & [GLOBAL-ARC-50] Commercial brand scoring, H3_RES10_RING3 socio-POI & 63-column super_magnet_index.

CREATE OR REPLACE TEMP TABLE tmp_poi_brands_classified AS
WITH pois_norm AS (
    SELECT p.*, w.brand_wikidata,
        CASE WHEN w.brand_wikidata IS NOT NULL THEN 'wd:' || w.brand_wikidata ELSE NULL END AS wd_key,
        CASE WHEN NULLIF(TRIM(regexp_replace(strip_accents(REPLACE(LOWER(COALESCE(p.brand_label, '')), 'ß', 'ss')), '[^a-z0-9]+', ' ', 'g')), '') IS NOT NULL
             THEN 'bp:' || NULLIF(TRIM(regexp_replace(strip_accents(REPLACE(LOWER(COALESCE(p.brand_label, '')), 'ß', 'ss')), '[^a-z0-9]+', ' ', 'g')), '') ELSE NULL END AS bp_key,
        CASE WHEN NULLIF(TRIM(regexp_replace(strip_accents(REPLACE(LOWER(COALESCE(p.clean_label, '')), 'ß', 'ss')), '[^a-z0-9]+', ' ', 'g')), '') IS NOT NULL
             THEN 'nm:' || NULLIF(TRIM(regexp_replace(strip_accents(REPLACE(LOWER(COALESCE(p.clean_label, '')), 'ß', 'ss')), '[^a-z0-9]+', ' ', 'g')), '') ELSE NULL END AS nm_key
    FROM tmp_daas_pois p LEFT JOIN tmp_poi_wikidata w ON p.entity_id = w.entity_id
),
poi_chains AS (SELECT clean_label, COUNT(*) AS occ_cnt FROM tmp_daas_pois WHERE clean_label != '' GROUP BY 1),
active_brands AS (
    SELECT LOWER(TRIM(brand_pattern)) AS pat, LOWER(TRIM(affluence_tier)) AS tier, CAST(TRIM(affluence_score) AS DOUBLE) AS score, CAST(TRIM(gravity_weight) AS DOUBLE) AS gw,
        UPPER(TRIM(brand_kind)) AS bkind, TRIM(fallback_basic_category) AS fb_bc, (LOWER(TRIM(requires_brand_or_exact)) = 'true') AS req_exact,
        '(^|[^a-z0-9ßà-ÿœ])' || regexp_replace(LOWER(TRIM(brand_pattern)), '([.+*?^$()\[\]{}|\\])', '\\\1', 'g') || '($|[^a-z0-9ßà-ÿœ])' AS rx
    FROM tmp_cfg_brands_affluence WHERE LOWER(TRIM(enabled)) = 'true' AND TRIM(brand_pattern) != '*'
),
matched AS (
    SELECT p.entity_id, FIRST(b.tier ORDER BY length(b.pat) DESC, b.score DESC, b.pat ASC) AS matched_tier, FIRST(b.score ORDER BY length(b.pat) DESC, b.score DESC, b.pat ASC) AS matched_score,
        FIRST(b.gw ORDER BY length(b.pat) DESC, b.score DESC, b.pat ASC) AS matched_gw, FIRST(b.bkind ORDER BY length(b.pat) DESC, b.score DESC, b.pat ASC) AS matched_kind
    FROM tmp_daas_pois p JOIN active_brands b ON p.clean_label != ''
      AND contains(p.clean_label, b.pat) AND regexp_matches(p.clean_label, b.rx)
      AND (NOT b.req_exact OR p.has_explicit_brand OR p.clean_label = b.pat OR p.primary_cat = b.fb_bc)
    GROUP BY 1
),
joined AS (
    SELECT p.*, c.occ_cnt, m.matched_tier, m.matched_score, m.matched_gw, m.matched_kind,
        COALESCE(cw.is_chain, cb.is_chain, cn.is_chain, FALSE) AS cat_is_chain,
        COALESCE(cw.occurrence_count, cb.occurrence_count, cn.occurrence_count, 0) AS cat_occ,
        COALESCE(cw.n_countries, cb.n_countries, cn.n_countries, 0) AS cat_n_countries,
        LOWER(COALESCE(cw.norm_name, cb.norm_name, cn.norm_name, '')) AS eff_norm_name,
        COALESCE(m.matched_kind, cw.inferred_brand_kind, cb.inferred_brand_kind, cn.inferred_brand_kind, 'SERVICE_UTILITY')::VARCHAR AS eff_kind
    FROM pois_norm p LEFT JOIN poi_chains c ON p.clean_label = c.clean_label LEFT JOIN matched m ON p.entity_id = m.entity_id
    LEFT JOIN tmp_ov_poi_brand_catalog cw ON p.wd_key = cw.brand_key LEFT JOIN tmp_ov_poi_brand_catalog cb ON p.bp_key = cb.brand_key LEFT JOIN tmp_ov_poi_brand_catalog cn ON p.nm_key = cn.brand_key
    WHERE p.h3_res9 > 0
)
SELECT entity_id, h3_res9, CASE WHEN h3_res10 > 0 THEN h3_res10 WHEN h3_res9 > 0 THEN h3_to_children_udf(h3_res9, 10)[1]::BIGINT ELSE 0::BIGINT END AS h3_res10,
    primary_cat, secondary_cat, brand_label, clean_label, eff_kind AS brand_kind,
    (COALESCE(has_explicit_brand, FALSE) OR brand_wikidata IS NOT NULL OR COALESCE(matched_tier, 'neutral') IN ('premium', 'discount')
     OR CASE WHEN {has_ov_chains_sql} THEN cat_is_chain ELSE COALESCE(occ_cnt, 1) >= {min_chain_occurrences} END)::BOOLEAN AS is_chain,
    COALESCE(matched_tier, 'neutral')::VARCHAR AS affluence_tier, COALESCE(matched_score, {score_neutral})::DOUBLE AS brand_score,
    CASE WHEN matched_gw IS NOT NULL THEN CASE WHEN matched_kind IN ('PARCEL_LOCKER', 'EV_CHARGING', 'ATM_KIOSK', 'BETTING_GAMBLING') THEN LEAST(matched_gw, 0.20) ELSE matched_gw END
         WHEN eff_kind IN ('PARCEL_LOCKER', 'EV_CHARGING', 'ATM_KIOSK', 'BETTING_GAMBLING') OR primary_cat IN ('ev_charging_station', 'atm', 'photo_booth', 'casino', 'betting_agency', 'gambling_and_betting') OR regexp_matches(COALESCE(NULLIF(eff_norm_name, ''), LOWER(clean_label), ''), '{util_excl_rx}') THEN 0.20
         WHEN cat_is_chain AND cat_occ >= 20 AND cat_n_countries >= 1 AND eff_kind IN ('RETAIL_LOCOMOTIVE', 'HOSPITALITY_CHAIN') AND primary_cat IN ({eligible_loco_cats_in}) THEN 1.15
         ELSE 1.0 END::DOUBLE AS gravity_weight,
    COALESCE((matched_kind IS NOT NULL AND matched_kind IN ('PARCEL_LOCKER', 'EV_CHARGING', 'ATM_KIOSK', 'BETTING_GAMBLING'))
         OR (matched_kind IS NULL AND (eff_kind IN ('PARCEL_LOCKER', 'EV_CHARGING', 'ATM_KIOSK', 'BETTING_GAMBLING') OR primary_cat IN ('ev_charging_station', 'atm', 'photo_booth', 'casino', 'betting_agency', 'gambling_and_betting') OR regexp_matches(COALESCE(NULLIF(eff_norm_name, ''), LOWER(clean_label), ''), '{util_excl_rx}'))), FALSE)::BOOLEAN AS is_non_commercial
FROM joined;

CREATE OR REPLACE TEMP TABLE tmp_daas_socio_res9 AS
WITH active_c10 AS (SELECT DISTINCT h3_res10 FROM tmp_road_magnets WHERE h3_res10 > 0),
ring3_r10_pois AS (SELECT r.h3_res10 AS center_res10, p.* FROM (SELECT h3_res10, unnest(h3_grid_disk_udf(h3_res10, {socio_ring_k}))::BIGINT AS r10_nbr FROM active_c10) r JOIN tmp_poi_brands_classified p ON r.r10_nbr = p.h3_res10 WHERE NOT p.is_non_commercial),
cat_probs AS (SELECT center_res10, primary_cat, COUNT(*)::DOUBLE / SUM(COUNT(*)) OVER (PARTITION BY center_res10) AS p_cat FROM ring3_r10_pois GROUP BY 1, 2),
entropy_r10 AS (SELECT center_res10 AS h3_res10, ROUND(-SUM(p_cat * LN(GREATEST(p_cat, {entropy_eps}))), 4) AS poi_shannon_entropy FROM cat_probs GROUP BY 1),
agg_r10 AS (
    SELECT center_res10 AS h3_res10, ROUND(COALESCE(COUNT(*) FILTER (WHERE NOT is_chain)::DOUBLE / NULLIF(COUNT(*), 0), 0.0), 4) AS independent_poi_ratio,
        ROUND(COALESCE(AVG(brand_score), {score_neutral}), 2) AS affluence_brand_score,
        ROUND(COALESCE(COUNT(*) FILTER (WHERE primary_cat IN ({day_cats_in}))::DOUBLE / NULLIF(COUNT(*) FILTER (WHERE primary_cat IN ({day_night_cats_in})), 0), {fb_day_night}), 4) AS day_vs_night_ratio,
        ROUND(COALESCE(COUNT(*) FILTER (WHERE primary_cat IN ({med_spec_cats_in}) OR secondary_cat IN ({med_spec_cats_in}))::DOUBLE / NULLIF(COUNT(*) FILTER (WHERE primary_cat IN ({med_all_cats_in}) OR secondary_cat IN ({med_all_cats_in})), 0), 0.0), 4) AS med_specialist_ratio,
        ROUND(1.0 - EXP(-COUNT(*)::DOUBLE / {conf_socio_scale}), 4) AS conf_socio_poi
    FROM ring3_r10_pois GROUP BY 1
),
combined AS (
    SELECT a.h3_res10, h3_to_parent_macro(a.h3_res10, 9)::BIGINT AS h3_res9, COALESCE(e.poi_shannon_entropy, 0.0)::DOUBLE AS poi_shannon_entropy, COALESCE(s.independent_poi_ratio, 0.0)::DOUBLE AS independent_poi_ratio,
        COALESCE(s.affluence_brand_score, {score_neutral})::DOUBLE AS affluence_brand_score, COALESCE(s.day_vs_night_ratio, {fb_day_night})::DOUBLE AS day_vs_night_ratio, COALESCE(s.med_specialist_ratio, 0.0)::DOUBLE AS med_specialist_ratio, COALESCE(s.conf_socio_poi, 0.0)::DOUBLE AS conf_socio_poi
    FROM active_c10 a LEFT JOIN entropy_r10 e ON a.h3_res10 = e.h3_res10 LEFT JOIN agg_r10 s ON a.h3_res10 = s.h3_res10
),
r9_scores AS (SELECT h3_res9, AVG(affluence_brand_score) AS r9_score FROM combined WHERE h3_res9 > 0 GROUP BY 1),
ring3_grad AS (
    SELECT c1.h3_res9, ROUND(c1.r9_score - AVG(c2.r9_score), 2)::DOUBLE AS local_gradient_k3
    FROM r9_scores c1 JOIN (SELECT h3_res9, unnest(h3_grid_disk_udf(h3_res9, {grad_ring_k}))::BIGINT AS r9_k3 FROM r9_scores) k3 ON c1.h3_res9 = k3.h3_res9
    JOIN r9_scores c2 ON k3.r9_k3 = c2.h3_res9 WHERE k3.r9_k3 != c1.h3_res9 GROUP BY 1, c1.r9_score
)
SELECT c.*, COALESCE(g.local_gradient_k3, 0.0)::DOUBLE AS local_gradient_k3 FROM combined c LEFT JOIN ring3_grad g ON c.h3_res9 = g.h3_res9;

CREATE OR REPLACE TABLE {out_magnet_index_table} AS
SELECT m.magnet_id::VARCHAR AS magnet_id, m.h3_res12::BIGINT AS h3_res12, m.h3_res11::BIGINT AS h3_res11, m.h3_res10::BIGINT AS h3_res10, m.h3_res9::BIGINT AS h3_res9, m.h3_res8::BIGINT AS h3_res8,
    m.anchor_res11_h3_res12::BIGINT AS anchor_res11_h3_res12, m.anchor_res9_h3_res12::BIGINT AS anchor_res9_h3_res12, COALESCE(m.div_hash_id, st.div_hash_id, 0)::BIGINT AS div_hash_id,
    m.segment_id::VARCHAR AS segment_id, m.crossroad_segments_cnt::SMALLINT AS crossroad_segments_cnt, m.road_class::VARCHAR AS road_class, m.road_subclass::VARCHAR AS road_subclass,
    m.max_speed_kmh::SMALLINT AS max_speed_kmh, m.is_cobblestone_seg::BOOLEAN AS is_cobblestone_seg,
    st.postcode::VARCHAR AS postcode, COALESCE(m.street_fr, st.street_fr)::VARCHAR AS street_fr, COALESCE(m.street_nl, st.street_nl)::VARCHAR AS street_nl,
    COALESCE(NULLIF(m.street_norm_fr, ''), st.street_norm_fr)::VARCHAR AS street_norm_fr, COALESCE(NULLIF(m.street_norm_nl, ''), st.street_norm_nl)::VARCHAR AS street_norm_nl,
    COALESCE(st.house_numbers, []::VARCHAR[])::VARCHAR[] AS house_numbers, COALESCE(st.has_bosa_address, FALSE)::BOOLEAN AS has_bosa_address,
    COALESCE(st.n_buildings, 0)::SMALLINT AS n_buildings, COALESCE(st.n_house_numbers, 0)::SMALLINT AS n_house_numbers, COALESCE(st.n_bosa_units, 0)::SMALLINT AS n_bosa_units, COALESCE(st.n_addresses, 0)::SMALLINT AS n_addresses, COALESCE(st.verticality_ratio, 1.0)::DOUBLE AS verticality_ratio,
    COALESCE(st.n_pois, 0)::SMALLINT AS n_pois, COALESCE(st.n_land_uses, 0)::SMALLINT AS n_land_uses, COALESCE(st.n_stops, 0)::SMALLINT AS n_stops, COALESCE(st.n_routes, 0)::SMALLINT AS n_routes, COALESCE(st.has_tram, FALSE)::BOOLEAN AS has_tram, COALESCE(st.has_bus, FALSE)::BOOLEAN AS has_bus,
    COALESCE(mo.built_coverage_2d, 0.0)::DOUBLE AS built_coverage_2d, COALESCE(mo.floor_area_ratio_3d, 0.0)::DOUBLE AS floor_area_ratio_3d, COALESCE(mo.height_harmony_cv, 0.0)::DOUBLE AS height_harmony_cv,
    CASE WHEN COALESCE(mo.residential_purity_3d, 0.0) > 0.0 THEN mo.residential_purity_3d WHEN COALESCE(st.n_bosa_units, 0) > 0 THEN ROUND(LEAST(1.0, st.n_bosa_units::DOUBLE / GREATEST(st.n_addresses, st.n_bosa_units, 1)), 4) ELSE 0.0 END::DOUBLE AS residential_purity_3d,
    COALESCE(rc.calm_street_ratio, {fb_calm})::DOUBLE AS calm_street_ratio, COALESCE(rc.traffic_stress_index, {fb_stress})::DOUBLE AS traffic_stress_index, COALESCE(rc.dead_end_node_ratio, 0.0)::DOUBLE AS dead_end_node_ratio, COALESCE(rc.cobblestone_ratio, 0.0)::DOUBLE AS cobblestone_ratio, COALESCE(rc.true_canopy_ratio, 0.0)::DOUBLE AS true_canopy_ratio,
    COALESCE(nu.dist_motorway_track_m, {fb_mw})::DOUBLE AS dist_motorway_track_m, COALESCE(nu.dist_primary_track_m, {fb_pr})::DOUBLE AS dist_primary_track_m, COALESCE(nu.dist_rail_track_m, {fb_rl})::DOUBLE AS dist_rail_track_m, COALESCE(nu.dist_tram_track_m, {fb_tr})::DOUBLE AS dist_tram_track_m, COALESCE(nu.dist_bus_route_m, {fb_bu})::DOUBLE AS dist_bus_route_m,
    COALESCE(nu.dist_industrial_m, {fb_in})::DOUBLE AS dist_industrial_m, COALESCE(nu.dist_nightlife_m, {fb_nl})::DOUBLE AS dist_nightlife_m, COALESCE(nu.dist_park_perim_m, {fb_pk})::DOUBLE AS dist_park_perim_m, COALESCE(nu.dist_campus_perim_m, {fb_cp})::DOUBLE AS dist_campus_perim_m, COALESCE(nu.dist_aerodrome_perim_m, {fb_ae})::DOUBLE AS dist_aerodrome_perim_m,
    COALESCE(so.poi_shannon_entropy, 0.0)::DOUBLE AS poi_shannon_entropy, COALESCE(so.independent_poi_ratio, 0.0)::DOUBLE AS independent_poi_ratio, COALESCE(so.affluence_brand_score, {score_neutral})::DOUBLE AS affluence_brand_score, COALESCE(so.day_vs_night_ratio, {fb_day_night})::DOUBLE AS day_vs_night_ratio, COALESCE(so.med_specialist_ratio, 0.0)::DOUBLE AS med_specialist_ratio, COALESCE(so.local_gradient_k3, 0.0)::DOUBLE AS local_gradient_k3,
    COALESCE(mo.conf_3d_morpho, {fb_conf_morpho})::DOUBLE AS conf_3d_morpho, COALESCE(rc.conf_road_attrs, {fb_conf_road})::DOUBLE AS conf_road_attrs, COALESCE(so.conf_socio_poi, 0.0)::DOUBLE AS conf_socio_poi,
    ROUND((COALESCE(mo.conf_3d_morpho, {fb_conf_morpho}) * {w_conf_morpho} + COALESCE(rc.conf_road_attrs, {fb_conf_road}) * {w_conf_road} + COALESCE(so.conf_socio_poi, 0.0) * {w_conf_socio}) / {w_conf_sum}, 4)::DOUBLE AS daas_confidence_score,
    ST_Multi(m.pt_0d_3812)::GEOMETRY('{metric_crs}') AS geometry
FROM tmp_road_magnets m LEFT JOIN tmp_magnet_bosa_stats st ON m.h3_res12 = st.h3_res12 LEFT JOIN tmp_daas_morpho_res9 mo ON m.h3_res9 = mo.h3_res9
LEFT JOIN tmp_daas_road_canopy_res9 rc ON m.h3_res9 = rc.h3_res9 LEFT JOIN tmp_magnet_nuisances nu ON m.h3_res12 = nu.h3_res12 LEFT JOIN tmp_daas_socio_res9 so ON m.h3_res10 = so.h3_res10
ORDER BY m.h3_res12 ASC;
