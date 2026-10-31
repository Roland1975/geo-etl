-- core/sql/super_entity/01_lookups_init.sql
-- VERSION ID: 01
-- [REG-SUPER-01] Initializes temporary lookup and master entity tables for Stage 18.

CREATE OR REPLACE TEMP TABLE tmp_div_lookup (
    h3_cell BIGINT,
    divisions STRUCT(
        country VARCHAR, region_fr VARCHAR, region_nl VARCHAR,
        admin_fr VARCHAR, admin_nl VARCHAR, locality_fr VARCHAR, locality_nl VARCHAR,
        neighborhood_fr VARCHAR, neighborhood_nl VARCHAR
    )
);

CREATE OR REPLACE TEMP TABLE tmp_topo_lookup (
    building_id VARCHAR, best_pass INTEGER, best_segment_id VARCHAR, facing_segment_ids VARCHAR[],
    facing_legs STRUCT(segment_id VARCHAR, class VARCHAR, distance_pass INTEGER, r_fr VARCHAR, r_nl VARCHAR)[],
    road_norms_fr VARCHAR[], road_norms_nl VARCHAR[],
    topo_flags STRUCT(
        is_face_to_primary BOOLEAN, is_face_to_secondary BOOLEAN, is_face_to_tertiary BOOLEAN,
        is_face_to_residential BOOLEAN, is_facing_road_with_tram BOOLEAN, is_facing_road_with_bus BOOLEAN,
        has_pass_1 BOOLEAN, has_pass_2 BOOLEAN, has_pass_3 BOOLEAN, has_pass_4 BOOLEAN
    )
);

CREATE OR REPLACE TEMP TABLE tmp_road_has_bld (segment_id VARCHAR);

CREATE OR REPLACE TEMP TABLE tmp_master_entities (
    entity_id VARCHAR, entity_role VARCHAR, theme VARCHAR, type VARCHAR, has_name BOOLEAN,
    primary_cat VARCHAR, secondary_cat VARCHAR, semantic_domain VARCHAR,
    name VARCHAR, name_fr VARCHAR, name_nl VARCHAR, street_fr VARCHAR, street_nl VARCHAR,
    street_norm_fr VARCHAR, street_norm_nl VARCHAR, name_norm_fr VARCHAR, name_norm_nl VARCHAR,
    house_number VARCHAR, unit VARCHAR, postcode VARCHAR, geometry GEOMETRY('EPSG:3812'),
    xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE,
    h3_cell BIGINT, h3_res8 BIGINT[], h3_res9 BIGINT[], h3_res10 BIGINT[]
);