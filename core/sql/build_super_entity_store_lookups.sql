-- core/sql/build_super_entity_store_lookups.sql
-- VERSION ID: 03
-- [REG-SUPER-01] Builds administrative division (L1..L5), topological road-facing legs + transit co-presence flags, and active road-building lookup tables.

CREATE OR REPLACE TEMP TABLE tmp_div_lookup (
    h3_cell BIGINT,
    divisions STRUCT(
        country VARCHAR, region_fr VARCHAR, region_nl VARCHAR,
        admin_fr VARCHAR, admin_nl VARCHAR, locality_fr VARCHAR, locality_nl VARCHAR,
        neighborhood_fr VARCHAR, neighborhood_nl VARCHAR
    )
);

CREATE OR REPLACE TEMP TABLE tmp_topo_lookup (
    building_id VARCHAR,
    best_pass INTEGER,
    best_segment_id VARCHAR,
    facing_segment_ids VARCHAR[],
    facing_legs STRUCT(
        segment_id VARCHAR, class VARCHAR, distance_pass INTEGER, r_fr VARCHAR, r_nl VARCHAR
    )[],
    road_norms_fr VARCHAR[],
    road_norms_nl VARCHAR[],
    topo_flags STRUCT(
        is_face_to_primary BOOLEAN, is_face_to_secondary BOOLEAN,
        is_face_to_tertiary BOOLEAN, is_face_to_residential BOOLEAN,
        is_facing_road_with_tram BOOLEAN, is_facing_road_with_bus BOOLEAN,
        has_pass_1 BOOLEAN, has_pass_2 BOOLEAN, has_pass_3 BOOLEAN, has_pass_4 BOOLEAN
    )
);

CREATE OR REPLACE TEMP TABLE tmp_road_has_bld (
    segment_id VARCHAR
);