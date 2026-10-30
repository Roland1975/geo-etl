-- core/sql/build_super_entity_store_sites.sql
-- VERSION ID: 04
-- [REG-SUPER-01] & [GLOBAL-ARC-36] Materializes Table 2 (super_sites_consolidated) with normalized primary_cat and topo_match_status.

CREATE TABLE {out_sites_table} AS
WITH default_flags AS (
    SELECT STRUCT_PACK(
        is_face_to_primary := FALSE, is_face_to_secondary := FALSE,
        is_face_to_tertiary := FALSE, is_face_to_residential := FALSE,
        is_facing_road_with_tram := FALSE, is_facing_road_with_bus := FALSE,
        has_pass_1 := FALSE, has_pass_2 := FALSE, has_pass_3 := FALSE, has_pass_4 := FALSE
    ) AS empty_topo
),
raw_sites AS (
    SELECT
        b.entity_id AS site_id,
        'BUILDING'::VARCHAR AS site_type,
        b.has_name,
        b.name_fr,
        b.name_nl,
        CASE
            WHEN b.primary_cat IN ('<NULL>', '') OR b.primary_cat IS NULL
                THEN COALESCE(NULLIF(b.imputed_cat, '<NULL>'), 'unclassified')
            ELSE b.primary_cat
        END AS primary_cat,
        COALESCE(NULLIF(b.imputed_cat, '<NULL>'), 'unclassified') AS imputed_cat,
        b.semantic_domain,
        b.best_pass,
        b.best_segment_id,
        b.facing_segment_ids,
        b.topo_match_status,
        b.topo_flags,
        b.addresses,
        b.pois,
        b.h3_cell,
        b.h3_res8,
        b.h3_res9,
        b.h3_res10
    FROM tmp_buildings_final b

    UNION ALL

    SELECT
        lu.entity_id AS site_id,
        'LAND_USE'::VARCHAR AS site_type,
        lu.has_name,
        lu.name_fr,
        lu.name_nl,
        CASE
            WHEN lu.primary_cat IN ('<NULL>', '') OR lu.primary_cat IS NULL THEN 'unclassified'
            ELSE lu.primary_cat
        END AS primary_cat,
        CASE
            WHEN lu.primary_cat IN ('<NULL>', '') OR lu.primary_cat IS NULL THEN 'unclassified'
            ELSE lu.primary_cat
        END AS imputed_cat,
        lu.semantic_domain,
        NULL::INTEGER AS best_pass,
        NULL::VARCHAR AS best_segment_id,
        []::VARCHAR[] AS facing_segment_ids,
        'SELF'::VARCHAR AS topo_match_status,
        (SELECT empty_topo FROM default_flags) AS topo_flags,
        []::STRUCT(address_id VARCHAR, number VARCHAR, unit VARCHAR, street_fr VARCHAR, street_nl VARCHAR, postcode VARCHAR, match_pass VARCHAR, match_score DOUBLE, match_distance_m DOUBLE)[] AS addresses,
        COALESCE(
            lpa.pois,
            []::STRUCT(poi_id VARCHAR, name_fr VARCHAR, name_nl VARCHAR, basic_category VARCHAR, category VARCHAR, match_pass VARCHAR, match_score DOUBLE, match_distance_m DOUBLE, is_h3_fused BOOLEAN)[]
        ) AS pois,
        lu.h3_cell,
        lu.h3_res8,
        lu.h3_res9,
        lu.h3_res10
    FROM tmp_land_use lu
    LEFT JOIN tmp_lu_poi_agg lpa ON lu.entity_id = lpa.land_use_id
)
SELECT
    s.site_id::VARCHAR AS site_id,
    s.site_type::VARCHAR AS site_type,
    COALESCE(s.has_name, FALSE)::BOOLEAN AS has_name,
    s.name_fr::VARCHAR AS name_fr,
    s.name_nl::VARCHAR AS name_nl,
    s.primary_cat::VARCHAR AS primary_cat,
    s.imputed_cat::VARCHAR AS imputed_cat,
    s.semantic_domain::VARCHAR AS semantic_domain,
    s.best_pass::INTEGER AS best_pass,
    s.best_segment_id::VARCHAR AS best_segment_id,
    s.facing_segment_ids::VARCHAR[] AS facing_segment_ids,
    s.topo_match_status::VARCHAR AS topo_match_status,
    s.topo_flags,
    COALESCE(
        d.divisions,
        STRUCT_PACK(country := NULL, region_fr := NULL, region_nl := NULL, admin_fr := NULL, admin_nl := NULL, locality_fr := NULL, locality_nl := NULL, neighborhood_fr := NULL, neighborhood_nl := NULL)::STRUCT(country VARCHAR, region_fr VARCHAR, region_nl VARCHAR, admin_fr VARCHAR, admin_nl VARCHAR, locality_fr VARCHAR, locality_nl VARCHAR, neighborhood_fr VARCHAR, neighborhood_nl VARCHAR)
    ) AS divisions,
    s.addresses,
    s.pois,
    s.h3_cell::BIGINT AS h3_cell,
    s.h3_res8::BIGINT[] AS h3_res8,
    s.h3_res9::BIGINT[] AS h3_res9,
    s.h3_res10::BIGINT[] AS h3_res10
FROM raw_sites s
LEFT JOIN tmp_div_lookup d ON s.h3_cell = d.h3_cell
ORDER BY s.h3_cell ASC, s.site_type ASC, s.site_id ASC;