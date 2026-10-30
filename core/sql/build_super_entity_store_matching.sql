-- core/sql/build_super_entity_store_matching.sql
-- VERSION ID: 10
-- [REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-25] & [GLOBAL-ARC-50] H3 Res 9 Ring 1 Hash-Joined multi-pass spatial and bilingual lexical matching.

CREATE OR REPLACE TEMP TABLE tmp_buildings AS
SELECT e.*, t.best_pass, t.best_segment_id,
    COALESCE(t.facing_segment_ids, []::VARCHAR[]) AS facing_segment_ids,
    COALESCE(t.facing_legs, []::STRUCT(segment_id VARCHAR, class VARCHAR, distance_pass INTEGER, r_fr VARCHAR, r_nl VARCHAR)[]) AS facing_legs,
    COALESCE(t.road_norms_fr, []::VARCHAR[]) AS road_norms_fr,
    COALESCE(t.road_norms_nl, []::VARCHAR[]) AS road_norms_nl,
    COALESCE(t.topo_flags, STRUCT_PACK(is_face_to_primary := FALSE, is_face_to_secondary := FALSE, is_face_to_tertiary := FALSE, is_face_to_residential := FALSE, is_facing_road_with_tram := FALSE, is_facing_road_with_bus := FALSE, has_pass_1 := FALSE, has_pass_2 := FALSE, has_pass_3 := FALSE, has_pass_4 := FALSE)) AS topo_flags
FROM tmp_master_entities e LEFT JOIN tmp_topo_lookup t ON e.entity_id = t.building_id WHERE e.entity_role = 'BUILDING';

CREATE OR REPLACE TEMP TABLE tmp_land_use AS
SELECT * FROM tmp_master_entities WHERE entity_role = 'LAND_USE';

CREATE OR REPLACE TEMP TABLE tmp_pts_ring9 AS
SELECT entity_id, entity_role, xmin, xmax, ymin, ymax,
    unnest(CASE WHEN h3_cell > 0 THEN h3_grid_disk_udf(h3_cell, 1) ELSE [0::BIGINT] END) AS h3_r9
FROM tmp_master_entities WHERE entity_role IN ('ADDRESS', 'POI', 'TRANSIT_STOP');

CREATE OR REPLACE TEMP TABLE tmp_bld_cells9 AS
SELECT entity_id AS building_id, xmin, xmax, ymin, ymax,
    unnest(CASE WHEN len(h3_res9) > 0 THEN h3_res9 WHEN h3_cell > 0 THEN [h3_cell] ELSE [0::BIGINT] END) AS h3_r9
FROM tmp_buildings;

CREATE OR REPLACE TEMP TABLE tmp_lu_cells9 AS
SELECT entity_id AS land_use_id, xmin, xmax, ymin, ymax,
    unnest(CASE WHEN len(h3_res9) > 0 THEN h3_res9 WHEN h3_cell > 0 THEN [h3_cell] ELSE [0::BIGINT] END) AS h3_r9
FROM tmp_land_use;

CREATE OR REPLACE TEMP TABLE tmp_addr_candidates AS
WITH cand_ids AS (
    SELECT DISTINCT p.entity_id AS address_id, b.building_id
    FROM tmp_pts_ring9 p JOIN tmp_bld_cells9 b ON p.h3_r9 = b.h3_r9
    WHERE p.entity_role = 'ADDRESS'
      AND b.xmin - {pass2_bld_m} <= p.xmax AND b.xmax + {pass2_bld_m} >= p.xmin
      AND b.ymin - {pass2_bld_m} <= p.ymax AND b.ymax + {pass2_bld_m} >= p.ymin
),
raw_pairs AS (
    SELECT c.address_id, c.building_id, ROUND(ST_Distance(a.geometry, b.geometry), 2) AS dist_m,
        COALESCE(GREATEST(
            COALESCE(list_aggr(list_transform(b.road_norms_fr, lambda x: jaro_winkler_similarity(a.street_norm_fr, x)), 'max'), 0.0),
            COALESCE(list_aggr(list_transform(b.road_norms_nl, lambda x: jaro_winkler_similarity(a.street_norm_nl, x)), 'max'), 0.0),
            COALESCE(list_aggr(list_transform(b.road_norms_fr, lambda x: jaro_winkler_similarity(a.street_norm_nl, x)), 'max'), 0.0),
            COALESCE(list_aggr(list_transform(b.road_norms_nl, lambda x: jaro_winkler_similarity(a.street_norm_fr, x)), 'max'), 0.0)
        ), 0.0) AS road_sim,
        len(b.road_norms_fr) = 0 AND len(b.road_norms_nl) = 0 AS no_road_name
    FROM cand_ids c
    JOIN tmp_master_entities a ON c.address_id = a.entity_id
    JOIN tmp_buildings b ON c.building_id = b.entity_id
    WHERE ST_DWithin(a.geometry, b.geometry, {pass2_bld_m})
),
scored AS (
    SELECT address_id, building_id, dist_m,
        CASE WHEN dist_m <= {pass1_tol_m} THEN 'PASS_1_CONTAINS' WHEN dist_m <= {pass2_bld_m} AND (road_sim >= {lex_threshold} OR (no_road_name AND dist_m <= {pass3_prox_m})) THEN 'PASS_2_META_10M' WHEN dist_m <= {pass3_prox_m} THEN 'PASS_3_PROX_3M' ELSE NULL END AS match_pass,
        ROUND(CASE WHEN dist_m <= {pass1_tol_m} THEN GREATEST(road_sim, {pass1_min_score}) WHEN road_sim > 0.0 THEN road_sim WHEN dist_m <= {pass3_prox_m} THEN {hosting_compat_score} ELSE 0.0 END, 4) AS comp_score
    FROM raw_pairs
)
SELECT address_id, building_id, dist_m, match_pass,
       CASE WHEN match_pass = 'PASS_1_CONTAINS' THEN GREATEST(comp_score, {pass1_min_score})
            WHEN match_pass = 'PASS_3_PROX_3M' THEN GREATEST(comp_score, {pass3_min_score})
            ELSE comp_score END AS match_score
FROM scored WHERE match_pass IS NOT NULL
QUALIFY row_number() OVER (PARTITION BY address_id ORDER BY CASE match_pass WHEN 'PASS_1_CONTAINS' THEN 1 WHEN 'PASS_2_META_10M' THEN 2 ELSE 3 END ASC, match_score DESC, dist_m ASC, building_id ASC) = 1;

CREATE OR REPLACE TEMP TABLE tmp_bld_addr_agg AS
SELECT m.building_id,
    list_distinct(list_filter(list(a.street_norm_fr), lambda x: x IS NOT NULL AND x != '')) AS addr_norms_fr,
    list_distinct(list_filter(list(a.street_norm_nl), lambda x: x IS NOT NULL AND x != '')) AS addr_norms_nl,
    list_distinct(list_filter(list(a.house_number), lambda x: x IS NOT NULL AND x != '')) AS addr_numbers,
    list_distinct(list_filter(list(a.postcode), lambda x: x IS NOT NULL AND x != '')) AS addr_postcodes,
    list(STRUCT_PACK(address_id := a.entity_id, number := a.house_number, unit := a.unit, street_fr := a.street_fr, street_nl := a.street_nl, postcode := a.postcode, match_pass := m.match_pass, match_score := m.match_score, match_distance_m := m.dist_m) ORDER BY a.postcode ASC, a.street_fr ASC, a.house_number ASC, a.entity_id ASC) AS addresses
FROM tmp_addr_candidates m JOIN tmp_master_entities a ON m.address_id = a.entity_id GROUP BY m.building_id;

CREATE OR REPLACE TEMP TABLE tmp_buildings_enriched AS
SELECT b.*,
    list_distinct(list_concat(b.road_norms_fr, COALESCE(ba.addr_norms_fr, []::VARCHAR[]))) AS all_norms_fr,
    list_distinct(list_concat(b.road_norms_nl, COALESCE(ba.addr_norms_nl, []::VARCHAR[]))) AS all_norms_nl,
    COALESCE(ba.addr_numbers, []::VARCHAR[]) AS addr_numbers, COALESCE(ba.addr_postcodes, []::VARCHAR[]) AS addr_postcodes,
    COALESCE(ba.addresses, []::STRUCT(address_id VARCHAR, number VARCHAR, unit VARCHAR, street_fr VARCHAR, street_nl VARCHAR, postcode VARCHAR, match_pass VARCHAR, match_score DOUBLE, match_distance_m DOUBLE)[]) AS addresses
FROM tmp_buildings b LEFT JOIN tmp_bld_addr_agg ba ON b.entity_id = ba.building_id;

CREATE OR REPLACE TEMP TABLE tmp_poi_bld_matches AS
WITH cand_ids AS (
    SELECT DISTINCT p.entity_id AS poi_id, b.building_id
    FROM tmp_pts_ring9 p JOIN tmp_bld_cells9 b ON p.h3_r9 = b.h3_r9
    WHERE p.entity_role IN ('POI', 'TRANSIT_STOP')
      AND b.xmin - {pass2_bld_m} <= p.xmax AND b.xmax + {pass2_bld_m} >= p.xmin
      AND b.ymin - {pass2_bld_m} <= p.ymax AND b.ymax + {pass2_bld_m} >= p.ymin
),
raw_pairs AS (
    SELECT c.poi_id, p.semantic_domain AS poi_domain, c.building_id, b.semantic_domain AS bld_domain,
        b.h3_res8 AS bld_res8, b.h3_res9 AS bld_res9, b.h3_res10 AS bld_res10, ROUND(ST_Distance(p.geometry, b.geometry), 2) AS dist_m,
        GREATEST(
            COALESCE(list_aggr(list_transform(b.all_norms_fr, lambda x: jaro_winkler_similarity(p.street_norm_fr, x)), 'max'), 0.0),
            COALESCE(list_aggr(list_transform(b.all_norms_nl, lambda x: jaro_winkler_similarity(p.street_norm_nl, x)), 'max'), 0.0),
            COALESCE(list_aggr(list_transform(b.all_norms_fr, lambda x: jaro_winkler_similarity(p.street_norm_nl, x)), 'max'), 0.0),
            COALESCE(list_aggr(list_transform(b.all_norms_nl, lambda x: jaro_winkler_similarity(p.street_norm_fr, x)), 'max'), 0.0)
        ) AS street_sim,
        CASE WHEN p.house_number IS NOT NULL AND list_contains(b.addr_numbers, p.house_number) THEN {house_number_bonus} ELSE 0.0 END AS num_bonus,
        GREATEST(CASE WHEN p.name_norm_fr != '' AND b.name_norm_fr != '' THEN jaro_winkler_similarity(p.name_norm_fr, b.name_norm_fr) ELSE 0.0 END, CASE WHEN p.name_norm_nl != '' AND b.name_norm_nl != '' THEN jaro_winkler_similarity(p.name_norm_nl, b.name_norm_nl) ELSE 0.0 END) AS name_sim,
        CASE WHEN p.semantic_domain != 'GENERAL' AND p.semantic_domain = b.semantic_domain THEN {domain_match_score} WHEN (p.primary_cat IN ({hosting_cats_sql}) OR p.secondary_cat IN ({hosting_cats_sql})) AND b.primary_cat IN ('commercial', 'residential', 'civic', 'industrial', 'transportation', '<NULL>') THEN {hosting_compat_score} ELSE 0.0 END AS dom_score
    FROM cand_ids c
    JOIN tmp_master_entities p ON c.poi_id = p.entity_id
    JOIN tmp_buildings_enriched b ON c.building_id = b.entity_id
    WHERE ST_DWithin(p.geometry, b.geometry, {pass2_bld_m})
),
scored AS (
    SELECT poi_id, building_id, bld_res8, bld_res9, bld_res10, dist_m,
        (poi_domain != 'GENERAL' AND (poi_domain = bld_domain OR name_sim >= {lex_threshold})) AS fuse_bld_h3,
        LEAST(1.0, ROUND(GREATEST(street_sim + num_bonus, name_sim, dom_score), 4)) AS comp_score,
        CASE WHEN dist_m <= {pass1_tol_m} THEN 'PASS_1_CONTAINS' WHEN dist_m <= {pass2_bld_m} AND GREATEST(street_sim + num_bonus, name_sim, dom_score) >= {lex_threshold} THEN 'PASS_2_META_10M' WHEN dist_m <= {pass3_prox_m} THEN 'PASS_3_PROX_3M' ELSE NULL END AS match_pass
    FROM raw_pairs
)
SELECT poi_id, building_id, bld_res8, bld_res9, bld_res10, dist_m, fuse_bld_h3, match_pass,
       CASE WHEN match_pass = 'PASS_1_CONTAINS' THEN GREATEST(comp_score, {pass1_min_score}) WHEN match_pass = 'PASS_3_PROX_3M' THEN GREATEST(comp_score, {pass3_min_score}) ELSE comp_score END AS match_score
FROM scored WHERE match_pass IS NOT NULL
QUALIFY row_number() OVER (PARTITION BY poi_id ORDER BY CASE match_pass WHEN 'PASS_1_CONTAINS' THEN 1 WHEN 'PASS_2_META_10M' THEN 2 ELSE 3 END ASC, match_score DESC, dist_m ASC, building_id ASC) = 1;

CREATE OR REPLACE TEMP TABLE tmp_poi_lu_matches AS
WITH cand_ids AS (
    SELECT DISTINCT p.entity_id AS poi_id, lu.land_use_id
    FROM tmp_pts_ring9 p JOIN tmp_lu_cells9 lu ON p.h3_r9 = lu.h3_r9
    WHERE p.entity_role IN ('POI', 'TRANSIT_STOP')
      AND lu.xmin - {pass2_lu_m} <= p.xmax AND lu.xmax + {pass2_lu_m} >= p.xmin
      AND lu.ymin - {pass2_lu_m} <= p.ymax AND lu.ymax + {pass2_lu_m} >= p.ymin
),
raw_pairs AS (
    SELECT c.poi_id, p.semantic_domain AS poi_domain, c.land_use_id, lu.semantic_domain AS lu_domain,
        lu.h3_res8 AS lu_res8, lu.h3_res9 AS lu_res9, lu.h3_res10 AS lu_res10, ROUND(ST_Distance(p.geometry, lu.geometry), 2) AS dist_m,
        GREATEST(
            CASE WHEN p.semantic_domain != 'GENERAL' AND p.semantic_domain = lu.semantic_domain THEN {domain_match_score} ELSE 0.0 END,
            CASE WHEN p.name_norm_fr != '' AND lu.name_norm_fr != '' THEN jaro_winkler_similarity(p.name_norm_fr, lu.name_norm_fr) ELSE 0.0 END,
            CASE WHEN p.name_norm_nl != '' AND lu.name_norm_nl != '' THEN jaro_winkler_similarity(p.name_norm_nl, lu.name_norm_nl) ELSE 0.0 END
        ) AS lu_score
    FROM cand_ids c
    JOIN tmp_master_entities p ON c.poi_id = p.entity_id
    JOIN tmp_land_use lu ON c.land_use_id = lu.entity_id
    WHERE ST_DWithin(p.geometry, lu.geometry, {pass2_lu_m})
)
SELECT poi_id, land_use_id, lu_res8, lu_res9, lu_res10, dist_m, TRUE AS fuse_lu_h3,
       CASE WHEN dist_m <= {pass1_tol_m} THEN 'PASS_1_CONTAINS' WHEN dist_m <= {pass3_prox_m} THEN 'PASS_3_PROX_3M' ELSE 'PASS_2_META_10M' END AS match_pass,
       ROUND(CASE WHEN dist_m <= {pass1_tol_m} THEN GREATEST(lu_score, {pass1_min_score}) ELSE lu_score END, 4) AS match_score
FROM raw_pairs WHERE lu_score >= {lex_threshold}
QUALIFY row_number() OVER (PARTITION BY poi_id ORDER BY dist_m ASC, lu_score DESC, land_use_id ASC) = 1;