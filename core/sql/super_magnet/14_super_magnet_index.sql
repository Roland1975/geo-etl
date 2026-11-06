-- core/sql/super_magnet/14_super_magnet_index.sql
-- VERSION ID: 01
-- [REG-SUPER-01] & [GLOBAL-ARC-50] Materializes division_lookup and super_magnet_index (58 columns).

CREATE OR REPLACE TABLE {out_div_lookup_table} AS
SELECT div_hash_id::BIGINT AS div_hash_id,
    FIRST(l1_id)::VARCHAR AS l1_id, FIRST(country_fr)::VARCHAR AS country_fr, FIRST(country_nl)::VARCHAR AS country_nl,
    FIRST(l2_id)::VARCHAR AS l2_id, FIRST(region_fr)::VARCHAR AS region_fr, FIRST(region_nl)::VARCHAR AS region_nl,
    FIRST(l3_id)::VARCHAR AS l3_id, FIRST(admin_fr)::VARCHAR AS admin_fr, FIRST(admin_nl)::VARCHAR AS admin_nl,
    FIRST(l4_id)::VARCHAR AS l4_id, FIRST(locality_fr)::VARCHAR AS locality_fr, FIRST(locality_nl)::VARCHAR AS locality_nl,
    FIRST(l5_id)::VARCHAR AS l5_id, FIRST(neighborhood_fr)::VARCHAR AS neighborhood_fr, FIRST(neighborhood_nl)::VARCHAR AS neighborhood_nl,
    COUNT(*)::INTEGER AS magnets_and_cells_cnt
FROM tmp_point_divisions WHERE div_hash_id IS NOT NULL GROUP BY div_hash_id ORDER BY div_hash_id;

CREATE OR REPLACE TABLE {out_magnet_index_table} AS
SELECT m.magnet_id::VARCHAR AS magnet_id, m.h3_res12::BIGINT AS h3_res12, m.h3_res11::BIGINT AS h3_res11,
    m.h3_res10::BIGINT AS h3_res10, m.h3_res9::BIGINT AS h3_res9, m.h3_res8::BIGINT AS h3_res8,
    m.iso_origin_res9::BIGINT AS iso_origin_res9, m.iso_origin_res8::BIGINT AS iso_origin_res8,
    COALESCE(pd.div_hash_id, pd9.div_hash_id, 0)::BIGINT AS div_hash_id,
    m.segment_id::VARCHAR AS segment_id, m.crossroad_segments_cnt::SMALLINT AS crossroad_segments_cnt,
    m.road_class::VARCHAR AS road_class, m.road_subclass::VARCHAR AS road_subclass,
    m.max_speed_kmh::SMALLINT AS max_speed_kmh, m.is_cobblestone_seg::BOOLEAN AS is_cobblestone_seg,
    ea.postcode::VARCHAR AS postcode, m.street_fr::VARCHAR AS street_fr, m.street_nl::VARCHAR AS street_nl,
    m.street_norm_fr::VARCHAR AS street_norm_fr, m.street_norm_nl::VARCHAR AS street_norm_nl,
    COALESCE(ea.house_numbers, []::VARCHAR[])::VARCHAR[] AS house_numbers, COALESCE(ea.n_addresses > 0, FALSE)::BOOLEAN AS has_bosa_address,
    COALESCE(ea.n_buildings, 0)::SMALLINT AS n_buildings, COALESCE(ea.n_house_numbers, 0)::SMALLINT AS n_house_numbers,
    COALESCE(ea.n_bosa_units, 0)::SMALLINT AS n_bosa_units, COALESCE(ea.n_addresses, 0)::SMALLINT AS n_addresses,
    ROUND(COALESCE(ea.n_addresses::DOUBLE / NULLIF(ea.n_house_numbers, 0), 1.0), 2)::DOUBLE AS verticality_ratio,
    COALESCE(ea.n_pois, 0)::SMALLINT AS n_pois, COALESCE(ea.n_land_uses, 0)::SMALLINT AS n_land_uses,
    COALESCE(ea.n_stops, 0)::SMALLINT AS n_stops, COALESCE(rt.n_routes, 0)::SMALLINT AS n_routes,
    COALESCE(rt.has_tram, FALSE)::BOOLEAN AS has_tram, COALESCE(rt.has_bus, FALSE)::BOOLEAN AS has_bus,
    COALESCE(mo.built_coverage_2d, 0.0)::DOUBLE AS built_coverage_2d, COALESCE(mo.floor_area_ratio_3d, 0.0)::DOUBLE AS floor_area_ratio_3d,
    COALESCE(mo.height_harmony_cv, 0.0)::DOUBLE AS height_harmony_cv, COALESCE(mo.residential_purity_3d, 0.0)::DOUBLE AS residential_purity_3d,
    COALESCE(rc.calm_street_ratio, 0.5)::DOUBLE AS calm_street_ratio, COALESCE(rc.traffic_stress_index, 0.3)::DOUBLE AS traffic_stress_index,
    COALESCE(rc.dead_end_node_ratio, 0.0)::DOUBLE AS dead_end_node_ratio, COALESCE(rc.cobblestone_ratio, 0.0)::DOUBLE AS cobblestone_ratio,
    COALESCE(rc.true_canopy_ratio, 0.0)::DOUBLE AS true_canopy_ratio,
    nu.dist_motorway_track_m, nu.dist_primary_track_m, nu.dist_rail_track_m, nu.dist_industrial_m, nu.dist_nightlife_m,
    COALESCE(so.poi_shannon_entropy, 0.0)::DOUBLE AS poi_shannon_entropy, COALESCE(so.independent_poi_ratio, 0.0)::DOUBLE AS independent_poi_ratio,
    COALESCE(so.affluence_brand_score, {score_neutral})::DOUBLE AS affluence_brand_score, COALESCE(so.day_vs_night_ratio, 0.5)::DOUBLE AS day_vs_night_ratio,
    COALESCE(so.med_specialist_ratio, 0.0)::DOUBLE AS med_specialist_ratio, COALESCE(gr.local_gradient_k3, 0.0)::DOUBLE AS local_gradient_k3,
    COALESCE(mo.conf_3d_morpho, 0.5)::DOUBLE AS conf_3d_morpho, COALESCE(rc.conf_road_attrs, 0.8)::DOUBLE AS conf_road_attrs,
    COALESCE(so.conf_socio_poi, 0.0)::DOUBLE AS conf_socio_poi,
    ROUND(0.45 * COALESCE(mo.conf_3d_morpho, 0.5) + 0.35 * COALESCE(rc.conf_road_attrs, 0.8) + 0.20 * COALESCE(so.conf_socio_poi, 0.0), 4)::DOUBLE AS daas_confidence_score,
    ST_Multi(m.pt_0d_3812)::GEOMETRY('EPSG:3812') AS geometry
FROM tmp_road_magnets m LEFT JOIN tmp_point_divisions pd ON m.h3_res12 = pd.pt_key LEFT JOIN tmp_point_divisions pd9 ON -m.h3_res9 = pd9.pt_key
LEFT JOIN tmp_magnet_entity_agg ea ON m.h3_res12 = ea.h3_res12 LEFT JOIN tmp_magnet_routes rt ON m.h3_res12 = rt.h3_res12
LEFT JOIN tmp_daas_morpho_res9 mo ON m.h3_res9 = mo.h3_res9 LEFT JOIN tmp_daas_road_canopy_res9 rc ON m.h3_res9 = rc.h3_res9
LEFT JOIN tmp_daas_nuisance_res12 nu ON m.h3_res12 = nu.h3_res12 LEFT JOIN tmp_daas_socio_res9 so ON m.h3_res9 = so.h3_res9
LEFT JOIN tmp_daas_grad_res9 gr ON m.h3_res9 = gr.h3_res9 ORDER BY m.h3_res12 ASC;
