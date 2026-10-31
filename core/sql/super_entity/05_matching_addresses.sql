-- core/sql/super_entity/05_matching_addresses.sql
-- VERSION ID: 01
-- [REG-SUPER-01] & [GLOBAL-ARC-50] H3 Res 9 Ring 1 Hash-Joined spatial/lexical address-to-building matching.

CREATE OR REPLACE TEMP TABLE tmp_buildings AS
SELECT e.*, t.best_pass, t.best_segment_id, COALESCE(t.facing_segment_ids, []::VARCHAR[]) AS facing_segment_ids,
    COALESCE(t.facing_legs, []::STRUCT(segment_id VARCHAR, class VARCHAR, distance_pass INTEGER, r_fr VARCHAR, r_nl VARCHAR)[]) AS facing_legs,
    COALESCE(t.road_norms_fr, []::VARCHAR[]) AS road_norms_fr, COALESCE(t.road_norms_nl, []::VARCHAR[]) AS road_norms_nl,
    COALESCE(t.topo_flags, STRUCT_PACK(is_face_to_primary := FALSE, is_face_to_secondary := FALSE, is_face_to_tertiary := FALSE, is_face_to_residential := FALSE, is_facing_road_with_tram := FALSE, is_facing_road_with_bus := FALSE, has_pass_1 := FALSE, has_pass_2 := FALSE, has_pass_3 := FALSE, has_pass_4 := FALSE)) AS topo_flags
FROM tmp_master_entities e LEFT JOIN tmp_topo_lookup t ON e.entity_id = t.building_id WHERE e.entity_role = 'BUILDING';

CREATE OR REPLACE TEMP TABLE tmp_land_use AS SELECT * FROM tmp_master_entities WHERE entity_role = 'LAND_USE';
CREATE OR REPLACE TEMP TABLE tmp_pts_ring9 AS SELECT entity_id, entity_role, xmin, xmax, ymin, ymax, unnest(CASE WHEN h3_cell > 0 THEN h3_grid_disk_udf(h3_cell, 1) ELSE [0::BIGINT] END) AS h3_r9 FROM tmp_master_entities WHERE entity_role IN ('ADDRESS', 'POI', 'TRANSIT_STOP');
CREATE OR REPLACE TEMP TABLE tmp_bld_cells9 AS SELECT entity_id AS building_id, xmin, xmax, ymin, ymax, unnest(CASE WHEN len(h3_res9) > 0 THEN h3_res9 WHEN h3_cell > 0 THEN [h3_cell] ELSE [0::BIGINT] END) AS h3_r9 FROM tmp_buildings;
CREATE OR REPLACE TEMP TABLE tmp_lu_cells9 AS SELECT entity_id AS land_use_id, xmin, xmax, ymin, ymax, unnest(CASE WHEN len(h3_res9) > 0 THEN h3_res9 WHEN h3_cell > 0 THEN [h3_cell] ELSE [0::BIGINT] END) AS h3_r9 FROM tmp_land_use;

CREATE OR REPLACE TEMP TABLE tmp_addr_candidates AS
WITH cand_ids AS (
    SELECT DISTINCT p.entity_id AS address_id, b.building_id FROM tmp_pts_ring9 p JOIN tmp_bld_cells9 b ON p.h3_r9 = b.h3_r9
    WHERE p.entity_role = 'ADDRESS' AND b.xmin - {pass2_bld_m} <= p.xmax AND b.xmax + {pass2_bld_m} >= p.xmin AND b.ymin - {pass2_bld_m} <= p.ymax AND b.ymax + {pass2_bld_m} >= p.ymin
),
raw_pairs AS (
    SELECT c.address_id, c.building_id, ROUND(ST_Distance(a.geometry, b.geometry), 2) AS dist_m,
        COALESCE(GREATEST(COALESCE(list_aggr(list_transform(b.road_norms_fr, lambda x: jaro_winkler_similarity(a.street_norm_fr, x)), 'max'), 0.0), COALESCE(list_aggr(list_transform(b.road_norms_nl, lambda x: jaro_winkler_similarity(a.street_norm_nl, x)), 'max'), 0.0), COALESCE(list_aggr(list_transform(b.road_norms_fr, lambda x: jaro_winkler_similarity(a.street_norm_nl, x)), 'max'), 0.0), COALESCE(list_aggr(list_transform(b.road_norms_nl, lambda x: jaro_winkler_similarity(a.street_norm_fr, x)), 'max'), 0.0)), 0.0) AS road_sim,
        len(b.road_norms_fr) = 0 AND len(b.road_norms_nl) = 0 AS no_road_name
    FROM cand_ids c JOIN tmp_master_entities a ON c.address_id = a.entity_id JOIN tmp_buildings b ON c.building_id = b.entity_id WHERE ST_DWithin(a.geometry, b.geometry, {pass2_bld_m})
),
scored AS (
    SELECT address_id, building_id, dist_m,
        CASE WHEN dist_m <= {pass1_tol_m} THEN 'PASS_1_CONTAINS' WHEN dist_m <= {pass2_bld_m} AND (road_sim >= {lex_threshold} OR (no_road_name AND dist_m <= {pass3_prox_m})) THEN 'PASS_2_META_10M' WHEN dist_m <= {pass3_prox_m} THEN 'PASS_3_PROX_3M' ELSE NULL END AS match_pass,
        ROUND(CASE WHEN dist_m <= {pass1_tol_m} THEN GREATEST(road_sim, {pass1_min_score}) WHEN road_sim > 0.0 THEN road_sim WHEN dist_m <= {pass3_prox_m} THEN {hosting_compat_score} ELSE 0.0 END, 4) AS comp_score
    FROM raw_pairs
)
SELECT address_id, building_id, dist_m, match_pass, CASE WHEN match_pass = 'PASS_1_CONTAINS' THEN GREATEST(comp_score, {pass1_min_score}) WHEN match_pass = 'PASS_3_PROX_3M' THEN GREATEST(comp_score, {pass3_min_score}) ELSE comp_score END AS match_score
FROM scored WHERE match_pass IS NOT NULL
QUALIFY row_number() OVER (PARTITION BY address_id ORDER BY CASE match_pass WHEN 'PASS_1_CONTAINS' THEN 1 WHEN 'PASS_2_META_10M' THEN 2 ELSE 3 END ASC, match_score DESC, dist_m ASC, building_id ASC) = 1;