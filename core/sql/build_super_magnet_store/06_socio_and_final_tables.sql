-- core/sql/build_super_magnet_store/06_socio_and_final_tables.sql
-- VERSION ID: 02
CREATE OR REPLACE TEMP TABLE tmp_daas_socio_res9 AS
WITH poi_chains AS (SELECT LOWER(COALESCE(NULLIF(TRIM(brand_name), ''), NULLIF(TRIM(name_fr), ''), '')) AS clean_label, COUNT(*) AS occ_cnt FROM tmp_poi_magnet_links GROUP BY 1),
poi_scored AS (
    SELECT p.h3_res9, p.primary_cat, p.secondary_cat, (p.brand_name IS NOT NULL OR COALESCE(c.occ_cnt, 1) >= {min_chain_occurrences}) AS is_chain,
        CASE WHEN {premium_cond_sql} THEN {score_premium} WHEN {discount_cond_sql} THEN {score_discount} ELSE {score_neutral} END AS brand_score
    FROM tmp_poi_magnet_links p LEFT JOIN poi_chains c ON LOWER(COALESCE(NULLIF(TRIM(p.brand_name), ''), NULLIF(TRIM(p.name_fr), ''), '')) = c.clean_label WHERE p.h3_res9 > 0
),
active_c9 AS (SELECT DISTINCT h3_res9 FROM tmp_road_magnets WHERE h3_res9 > 0),
ring1_pois AS (SELECT r.h3_res9 AS center_res9, p.* FROM (SELECT h3_res9, unnest(h3_grid_disk_udf(h3_res9, 1))::BIGINT AS r9_nbr FROM active_c9) r JOIN poi_scored p ON r.r9_nbr = p.h3_res9),
cat_probs AS (SELECT center_res9, primary_cat, COUNT(*)::DOUBLE / SUM(COUNT(*)) OVER (PARTITION BY center_res9) AS p_cat FROM ring1_pois GROUP BY 1, 2),
entropy_r9 AS (SELECT center_res9 AS h3_res9, ROUND(-SUM(p_cat * LN(GREATEST(p_cat, 1e-9))), 4) AS poi_shannon_entropy FROM cat_probs GROUP BY 1),
agg_r9 AS (
    SELECT center_res9 AS h3_res9, ROUND(COUNT(*) FILTER (WHERE NOT is_chain) * 1.0 / NULLIF(COUNT(*), 0), 4) AS independent_poi_ratio,
        ROUND(COALESCE(AVG(brand_score), {score_neutral}), 2) AS affluence_brand_score,
        ROUND(COALESCE(COUNT(*) FILTER (WHERE primary_cat IN ('cafe', 'casual_eatery', 'convenience_store', 'food_and_beverage_store', 'pharmacy', 'pharmacy_and_drug_store'))::DOUBLE / NULLIF(COUNT(*) FILTER (WHERE primary_cat IN ('cafe', 'casual_eatery', 'convenience_store', 'food_and_beverage_store', 'pharmacy', 'pharmacy_and_drug_store', 'bar', 'fast_food_restaurant')), 0), 0.5), 4) AS day_vs_night_ratio,
        ROUND(COALESCE(COUNT(*) FILTER (WHERE primary_cat IN ('dental_clinic', 'specialized_health_care', 'vision_or_eye_care_clinic', 'pediatric_clinic', 'physical_medicine_and_rehabilitation'))::DOUBLE / NULLIF(COUNT(*) FILTER (WHERE primary_cat IN ('doctors_office', 'dental_clinic', 'specialized_health_care', 'vision_or_eye_care_clinic', 'pediatric_clinic', 'physical_medicine_and_rehabilitation', 'hospital', 'health_care', 'outpatient_care_facility')), 0), 0.0), 4) AS med_specialist_ratio,
        ROUND(1.0 - EXP(-COUNT(*)::DOUBLE / 10.0), 4) AS conf_socio_poi
    FROM ring1_pois GROUP BY 1
),
combined AS (
    SELECT a.h3_res9, COALESCE(e.poi_shannon_entropy, 0.0)::DOUBLE AS poi_shannon_entropy, COALESCE(s.independent_poi_ratio, 0.0)::DOUBLE AS independent_poi_ratio,
        COALESCE(s.affluence_brand_score, {score_neutral})::DOUBLE AS affluence_brand_score, COALESCE(s.day_vs_night_ratio, 0.5)::DOUBLE AS day_vs_night_ratio,
        COALESCE(s.med_specialist_ratio, 0.0)::DOUBLE AS med_specialist_ratio, COALESCE(s.conf_socio_poi, 0.0)::DOUBLE AS conf_socio_poi
    FROM active_c9 a LEFT JOIN entropy_r9 e ON a.h3_res9 = e.h3_res9 LEFT JOIN agg_r9 s ON a.h3_res9 = s.h3_res9
),
ring3_grad AS (
    SELECT c1.h3_res9, ROUND(c1.affluence_brand_score - AVG(c2.affluence_brand_score), 2)::DOUBLE AS local_gradient_k3
    FROM combined c1 JOIN (SELECT h3_res9, unnest(h3_grid_disk_udf(h3_res9, 3))::BIGINT AS r9_k3 FROM active_c9) k3 ON c1.h3_res9 = k3.h3_res9
    JOIN combined c2 ON k3.r9_k3 = c2.h3_res9 WHERE k3.r9_k3 != c1.h3_res9 GROUP BY 1, c1.affluence_brand_score
)
SELECT c.*, COALESCE(g.local_gradient_k3, 0.0)::DOUBLE AS local_gradient_k3 FROM combined c LEFT JOIN ring3_grad g ON c.h3_res9 = g.h3_res9;

CREATE OR REPLACE TABLE {out_magnet_index_table} AS
WITH bld_agg AS (SELECT magnet_id, COUNT(DISTINCT entity_id)::SMALLINT AS n_buildings FROM tmp_link_bld_active GROUP BY 1),
addr_agg AS (
    SELECT magnet_id, FIRST(postcode) FILTER (WHERE postcode IS NOT NULL AND postcode != '') AS dir_pc,
        FIRST(street_fr) FILTER (WHERE street_fr IS NOT NULL AND street_fr != '') AS dir_fr, FIRST(street_nl) FILTER (WHERE street_nl IS NOT NULL AND street_nl != '') AS dir_nl,
        list_sort(list_distinct(list(house_number) FILTER (WHERE house_number IS NOT NULL AND house_number != ''))) AS house_numbers,
        COUNT(DISTINCT house_number) FILTER (WHERE house_number IS NOT NULL AND house_number != '')::SMALLINT AS n_house_numbers,
        COUNT(DISTINCT (COALESCE(house_number, '') || '#' || COALESCE(unit, ''))) FILTER (WHERE unit IS NOT NULL AND unit != '')::SMALLINT AS n_bosa_units,
        COUNT(DISTINCT entity_id)::SMALLINT AS n_addresses
    FROM tmp_addr_magnet_links WHERE magnet_id IS NOT NULL GROUP BY 1
),
seg_pc AS (SELECT segment_id, FIRST(postcode) FILTER (WHERE postcode IS NOT NULL) AS s_pc, FIRST(street_fr) FILTER (WHERE street_fr IS NOT NULL) AS s_fr, FIRST(street_nl) FILTER (WHERE street_nl IS NOT NULL) AS s_nl FROM tmp_addr_magnet_links WHERE segment_id IS NOT NULL GROUP BY 1),
cell_pc AS (SELECT h3_r9 AS h3_res9, FIRST(postcode) FILTER (WHERE postcode IS NOT NULL) AS c_pc FROM tmp_addr_magnet_links WHERE h3_r9 > 0 GROUP BY 1),
poi_agg AS (SELECT magnet_id, COUNT(DISTINCT entity_id)::SMALLINT AS n_pois FROM tmp_poi_magnet_links WHERE magnet_id IS NOT NULL GROUP BY 1),
lu_agg AS (SELECT mag_id AS magnet_id, COUNT(DISTINCT entity_id)::SMALLINT AS n_land_uses FROM (SELECT entity_id, unnest(magnet_ids) AS mag_id FROM tmp_lu_magnet_links) GROUP BY 1),
stop_agg AS (SELECT magnet_id, COUNT(DISTINCT entity_id)::SMALLINT AS n_stops FROM tmp_stop_magnet_links WHERE magnet_id IS NOT NULL GROUP BY 1)
SELECT m.magnet_id::VARCHAR AS magnet_id, m.h3_res12::BIGINT AS h3_res12, m.h3_res11::BIGINT AS h3_res11, m.h3_res10::BIGINT AS h3_res10, m.h3_res9::BIGINT AS h3_res9, m.h3_res8::BIGINT AS h3_res8,
    m.anchor_res11_h3_res12::BIGINT AS anchor_res11_h3_res12, m.anchor_res9_h3_res12::BIGINT AS anchor_res9_h3_res12, COALESCE(pd.div_hash_id, pd9.div_hash_id, 0)::BIGINT AS div_hash_id,
    m.segment_id::VARCHAR AS segment_id, m.crossroad_segments_cnt::SMALLINT AS crossroad_segments_cnt, m.road_class::VARCHAR AS road_class, m.road_subclass::VARCHAR AS road_subclass,
    m.max_speed_kmh::SMALLINT AS max_speed_kmh, m.is_cobblestone_seg::BOOLEAN AS is_cobblestone_seg,
    COALESCE(a.dir_pc, sp.s_pc, cp.c_pc)::VARCHAR AS postcode, COALESCE(m.street_fr, a.dir_fr, sp.s_fr)::VARCHAR AS street_fr, COALESCE(m.street_nl, a.dir_nl, sp.s_nl)::VARCHAR AS street_nl,
    COALESCE(NULLIF(m.street_norm_fr, ''), norm_lex(COALESCE(a.dir_fr, sp.s_fr, '')))::VARCHAR AS street_norm_fr, COALESCE(NULLIF(m.street_norm_nl, ''), norm_lex(COALESCE(a.dir_nl, sp.s_nl, '')))::VARCHAR AS street_norm_nl,
    COALESCE(a.house_numbers, []::VARCHAR[])::VARCHAR[] AS house_numbers, (COALESCE(a.n_addresses, 0) > 0)::BOOLEAN AS has_bosa_address,
    COALESCE(b.n_buildings, 0)::SMALLINT AS n_buildings, COALESCE(a.n_house_numbers, 0)::SMALLINT AS n_house_numbers, COALESCE(a.n_bosa_units, 0)::SMALLINT AS n_bosa_units, COALESCE(a.n_addresses, 0)::SMALLINT AS n_addresses,
    ROUND(COALESCE(a.n_addresses::DOUBLE / NULLIF(a.n_house_numbers, 0), 1.0), 2)::DOUBLE AS verticality_ratio,
    COALESCE(p.n_pois, 0)::SMALLINT AS n_pois, COALESCE(l.n_land_uses, 0)::SMALLINT AS n_land_uses, COALESCE(s.n_stops, 0)::SMALLINT AS n_stops, COALESCE(rt.n_routes, 0)::SMALLINT AS n_routes,
    COALESCE(rt.has_tram, FALSE)::BOOLEAN AS has_tram, COALESCE(rt.has_bus, FALSE)::BOOLEAN AS has_bus,
    COALESCE(mo.built_coverage_2d, 0.0)::DOUBLE AS built_coverage_2d, COALESCE(mo.floor_area_ratio_3d, 0.0)::DOUBLE AS floor_area_ratio_3d, COALESCE(mo.height_harmony_cv, 0.0)::DOUBLE AS height_harmony_cv, COALESCE(mo.residential_purity_3d, 0.0)::DOUBLE AS residential_purity_3d,
    COALESCE(rc.calm_street_ratio, 0.5)::DOUBLE AS calm_street_ratio, COALESCE(rc.traffic_stress_index, 2.0)::DOUBLE AS traffic_stress_index, COALESCE(rc.dead_end_node_ratio, 0.0)::DOUBLE AS dead_end_node_ratio, COALESCE(rc.cobblestone_ratio, 0.0)::DOUBLE AS cobblestone_ratio, COALESCE(rc.true_canopy_ratio, 0.0)::DOUBLE AS true_canopy_ratio,
    nu.dist_motorway_track_m, nu.dist_primary_track_m, nu.dist_rail_track_m, nu.dist_tram_track_m, nu.dist_bus_route_m, nu.dist_industrial_m, nu.dist_nightlife_m,
    COALESCE(so.poi_shannon_entropy, 0.0)::DOUBLE AS poi_shannon_entropy, COALESCE(so.independent_poi_ratio, 0.0)::DOUBLE AS independent_poi_ratio, COALESCE(so.affluence_brand_score, {score_neutral})::DOUBLE AS affluence_brand_score, COALESCE(so.day_vs_night_ratio, 0.5)::DOUBLE AS day_vs_night_ratio, COALESCE(so.med_specialist_ratio, 0.0)::DOUBLE AS med_specialist_ratio, COALESCE(so.local_gradient_k3, 0.0)::DOUBLE AS local_gradient_k3,
    COALESCE(mo.conf_3d_morpho, 0.35)::DOUBLE AS conf_3d_morpho, COALESCE(rc.conf_road_attrs, 0.50)::DOUBLE AS conf_road_attrs, COALESCE(so.conf_socio_poi, 0.0)::DOUBLE AS conf_socio_poi,
    ROUND((COALESCE(mo.conf_3d_morpho, 0.35) + COALESCE(rc.conf_road_attrs, 0.50) + COALESCE(so.conf_socio_poi, 0.0)) / 3.0, 4)::DOUBLE AS daas_confidence_score,
    ST_Multi(m.pt_0d_3812)::GEOMETRY('EPSG:3812') AS geometry
FROM tmp_road_magnets m LEFT JOIN tmp_point_divisions pd ON m.h3_res12 = pd.pt_key LEFT JOIN tmp_point_divisions pd9 ON -m.h3_res9 = pd9.pt_key
LEFT JOIN bld_agg b ON m.magnet_id = b.magnet_id LEFT JOIN addr_agg a ON m.magnet_id = a.magnet_id LEFT JOIN seg_pc sp ON m.segment_id = sp.segment_id LEFT JOIN cell_pc cp ON m.h3_res9 = cp.h3_res9
LEFT JOIN poi_agg p ON m.magnet_id = p.magnet_id LEFT JOIN lu_agg l ON m.magnet_id = l.magnet_id LEFT JOIN stop_agg s ON m.magnet_id = s.magnet_id LEFT JOIN tmp_magnet_routes rt ON m.h3_res12 = rt.h3_res12
LEFT JOIN tmp_daas_morpho_res9 mo ON m.h3_res9 = mo.h3_res9 LEFT JOIN tmp_daas_road_canopy_res9 rc ON m.h3_res9 = rc.h3_res9 LEFT JOIN tmp_daas_nuisance_res12 nu ON m.h3_res12 = nu.h3_res12 LEFT JOIN tmp_daas_socio_res9 so ON m.h3_res9 = so.h3_res9
ORDER BY m.h3_res12 ASC;

CREATE OR REPLACE TABLE {out_magnet_features_table} AS
WITH unified AS (
    SELECT b.entity_id, 'BUILDING'::VARCHAR AS entity_role, 'buildings'::VARCHAR AS theme, 'building'::VARCHAR AS type, b.has_name, (b.n_addrs > 0)::BOOLEAN AS has_bosa_address, b.primary_cat, b.secondary_cat,
        LOWER(REGEXP_REPLACE('bld_' || b.primary_cat || '__' || b.secondary_cat, '[^a-zA-Z0-9_]+', '_', 'g'))::VARCHAR AS tuple_slug, b.name_fr, b.name_nl, COALESCE(b.bosa_street_fr, bl.street_fr) AS street_fr, COALESCE(b.bosa_street_nl, bl.street_nl) AS street_nl,
        b.bosa_number AS house_number, b.bosa_unit AS unit, b.bosa_postcode AS postcode, bl.segment_id, bl.magnet_id, COALESCE(bl.magnet_ids, []::VARCHAR[]) AS magnet_ids, bl.h3_res12, bl.h3_res11, COALESCE(bl.h3_res9, b.h3_r9) AS h3_res9, bl.dist_centroid_m, bl.dist_facade_m
    FROM tmp_bld_3d_enriched b LEFT JOIN tmp_bld_links_agg bl ON b.entity_id = bl.entity_id
    UNION ALL SELECT entity_id, 'LAND_USE'::VARCHAR, 'base'::VARCHAR, 'land_use'::VARCHAR, has_name, FALSE::BOOLEAN, primary_cat, secondary_cat, tuple_slug, name_fr, name_nl, street_fr, street_nl, NULL::VARCHAR, NULL::VARCHAR, NULL::VARCHAR, segment_id, magnet_id, magnet_ids, h3_res12, h3_res11, h3_res9, dist_centroid_m, dist_facade_m FROM tmp_lu_magnet_links
    UNION ALL SELECT entity_id, 'ADDRESS'::VARCHAR, 'addresses'::VARCHAR, 'address'::VARCHAR, TRUE::BOOLEAN, TRUE::BOOLEAN, COALESCE(postcode, 'unknown')::VARCHAR, COALESCE(street_fr, street_nl, 'unknown')::VARCHAR, 'addr_bosa'::VARCHAR, NULL::VARCHAR, NULL::VARCHAR, street_fr, street_nl, house_number, unit, postcode, segment_id, magnet_id, CASE WHEN magnet_id IS NOT NULL THEN [magnet_id] ELSE []::VARCHAR[] END, h3_res12, h3_res11, COALESCE(h3_res9, h3_r9), dist_centroid_m, dist_facade_m FROM tmp_addr_magnet_links
    UNION ALL SELECT entity_id, 'POI'::VARCHAR, 'places'::VARCHAR, 'place'::VARCHAR, has_name, (building_id IS NOT NULL)::BOOLEAN, primary_cat, secondary_cat, tuple_slug, name_fr, name_nl, street_fr, street_nl, house_number, NULL::VARCHAR, postcode, segment_id, magnet_id, CASE WHEN magnet_id IS NOT NULL THEN [magnet_id] ELSE []::VARCHAR[] END, h3_res12, h3_res11, h3_res9, dist_centroid_m, dist_facade_m FROM tmp_poi_magnet_links
    UNION ALL SELECT entity_id, 'TRANSIT_STOP'::VARCHAR, 'transit'::VARCHAR, 'stop'::VARCHAR, has_name, FALSE::BOOLEAN, primary_cat, secondary_cat, tuple_slug, name_fr, name_nl, street_fr, street_nl, NULL::VARCHAR, NULL::VARCHAR, NULL::VARCHAR, segment_id, magnet_id, magnet_ids, h3_res12, h3_res11, h3_res9, dist_m, dist_m FROM tmp_stop_magnet_links
)
SELECT u.entity_id::VARCHAR AS entity_id, u.entity_role::VARCHAR AS entity_role, u.theme::VARCHAR AS theme, u.type::VARCHAR AS type, COALESCE(u.has_name, FALSE)::BOOLEAN AS has_name, COALESCE(u.has_bosa_address, FALSE)::BOOLEAN AS has_bosa_address,
    u.primary_cat::VARCHAR AS primary_cat, u.secondary_cat::VARCHAR AS secondary_cat, u.tuple_slug::VARCHAR AS tuple_slug, u.name_fr::VARCHAR AS name_fr, u.name_nl::VARCHAR AS name_nl, u.street_fr::VARCHAR AS street_fr, u.street_nl::VARCHAR AS street_nl,
    u.house_number::VARCHAR AS house_number, u.unit::VARCHAR AS unit, u.postcode::VARCHAR AS postcode, u.segment_id::VARCHAR AS segment_id, u.magnet_id::VARCHAR AS magnet_id, u.magnet_ids::VARCHAR[] AS magnet_ids,
    u.h3_res12::BIGINT AS h3_res12, u.h3_res11::BIGINT AS h3_res11, u.h3_res9::BIGINT AS h3_res9, COALESCE(pd.div_hash_id, pd9.div_hash_id, 0)::BIGINT AS div_hash_id, u.dist_centroid_m::DOUBLE AS dist_centroid_m, u.dist_facade_m::DOUBLE AS dist_facade_m
FROM unified u LEFT JOIN tmp_point_divisions pd ON u.h3_res12 = pd.pt_key LEFT JOIN tmp_point_divisions pd9 ON -u.h3_res9 = pd9.pt_key ORDER BY COALESCE(u.h3_res12, 0) ASC, u.entity_role ASC, u.entity_id ASC;
