-- core/sql/super_entity/09_atomic_table.sql
-- VERSION ID: 01
-- [REG-SUPER-01] & [GLOBAL-ARC-36] Materializes Table 1 (super_entities_atomic).

CREATE TABLE {out_atomic_table} AS
SELECT
    u.entity_id::VARCHAR AS entity_id,
    u.entity_role::VARCHAR AS entity_role,
    u.theme::VARCHAR AS theme,
    u.type::VARCHAR AS type,
    COALESCE(u.has_name, FALSE)::BOOLEAN AS has_name,
    u.primary_cat::VARCHAR AS primary_cat,
    u.secondary_cat::VARCHAR AS secondary_cat,
    u.semantic_domain::VARCHAR AS semantic_domain,
    u.name::VARCHAR AS name,
    u.name_fr::VARCHAR AS name_fr,
    u.name_nl::VARCHAR AS name_nl,
    u.street_fr::VARCHAR AS street_fr,
    u.street_nl::VARCHAR AS street_nl,
    u.house_number::VARCHAR AS house_number,
    u.postcode::VARCHAR AS postcode,
    u.host_building_id::VARCHAR AS host_building_id,
    u.host_land_use_id::VARCHAR AS host_land_use_id,
    u.host_target_type::VARCHAR AS host_target_type,
    u.match_pass::VARCHAR AS match_pass,
    u.match_score::DOUBLE AS match_score,
    u.match_distance_m::DOUBLE AS match_distance_m,
    u.is_h3_fused::BOOLEAN AS is_h3_fused,
    u.best_pass::INTEGER AS best_pass,
    u.best_segment_id::VARCHAR AS best_segment_id,
    u.facing_segment_ids::VARCHAR[] AS facing_segment_ids,
    u.topo_match_status::VARCHAR AS topo_match_status,
    u.topo_flags,
    COALESCE(d.divisions, STRUCT_PACK(country := NULL, region_fr := NULL, region_nl := NULL, admin_fr := NULL, admin_nl := NULL, locality_fr := NULL, locality_nl := NULL, neighborhood_fr := NULL, neighborhood_nl := NULL)::STRUCT(country VARCHAR, region_fr VARCHAR, region_nl VARCHAR, admin_fr VARCHAR, admin_nl VARCHAR, locality_fr VARCHAR, locality_nl VARCHAR, neighborhood_fr VARCHAR, neighborhood_nl VARCHAR)) AS divisions,
    u.h3_cell::BIGINT AS h3_cell,
    u.h3_res8::BIGINT[] AS h3_res8,
    u.h3_res9::BIGINT[] AS h3_res9,
    u.h3_res10::BIGINT[] AS h3_res10
FROM v_super_unified_atomic u
LEFT JOIN tmp_div_lookup d ON u.h3_cell = d.h3_cell
ORDER BY u.h3_cell ASC, u.entity_role ASC, u.entity_id ASC;