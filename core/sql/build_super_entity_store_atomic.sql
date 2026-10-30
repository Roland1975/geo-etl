-- core/sql/build_super_entity_store_atomic.sql
-- VERSION ID: 09
-- [REG-SUPER-01], [GLOBAL-ARC-36] & [GLOBAL-ARC-50] Reconciles Face-to-Face vs Address street via H3 Res 9 Ring 1 EQUI-JOIN (topo_match_status) and materializes Table 1 (super_entities_atomic).

CREATE OR REPLACE TEMP TABLE tmp_absorbed_lu_ids AS SELECT DISTINCT land_use_id FROM tmp_poi_lu_matches WHERE fuse_lu_h3 = TRUE;

CREATE OR REPLACE TEMP TABLE tmp_bld_poi_imputation AS
SELECT bm.building_id, FIRST(p.primary_cat ORDER BY bm.match_score DESC, bm.dist_m ASC, p.entity_id ASC) AS top_poi_cat,
    FIRST(p.semantic_domain ORDER BY bm.match_score DESC, bm.dist_m ASC, p.entity_id ASC) AS top_poi_domain,
    list(STRUCT_PACK(poi_id := p.entity_id, name_fr := p.name_fr, name_nl := p.name_nl, basic_category := p.primary_cat, category := p.secondary_cat, match_pass := bm.match_pass, match_score := bm.match_score, match_distance_m := bm.dist_m, is_h3_fused := bm.fuse_bld_h3) ORDER BY bm.match_score DESC, p.entity_id ASC) AS pois
FROM tmp_poi_bld_matches bm JOIN tmp_master_entities p ON bm.poi_id = p.entity_id GROUP BY bm.building_id;

CREATE OR REPLACE TEMP TABLE tmp_lu_poi_agg AS
SELECT lm.land_use_id, list(STRUCT_PACK(poi_id := p.entity_id, name_fr := p.name_fr, name_nl := p.name_nl, basic_category := p.primary_cat, category := p.secondary_cat, match_pass := lm.match_pass, match_score := lm.match_score, match_distance_m := lm.dist_m, is_h3_fused := lm.fuse_lu_h3) ORDER BY lm.match_score DESC, p.entity_id ASC) AS pois
FROM tmp_poi_lu_matches lm JOIN tmp_master_entities p ON lm.poi_id = p.entity_id GROUP BY lm.land_use_id;

CREATE OR REPLACE TEMP TABLE tmp_bld_addr_road AS
WITH bld_st AS (
    SELECT entity_id AS building_id, geometry,
           unnest(CASE WHEN h3_cell > 0 THEN h3_grid_disk_udf(h3_cell, 1) ELSE [0::BIGINT] END) AS h3_ring9,
           COALESCE(NULLIF(norm_lex(addresses[1].street_fr), ''), street_norm_fr, '') AS eff_fr,
           COALESCE(NULLIF(norm_lex(addresses[1].street_nl), ''), street_norm_nl, '') AS eff_nl
    FROM tmp_buildings_enriched
    WHERE len(facing_legs) = 0
      AND (COALESCE(NULLIF(norm_lex(addresses[1].street_fr), ''), street_norm_fr, '') != '' OR COALESCE(NULLIF(norm_lex(addresses[1].street_nl), ''), street_norm_nl, '') != '')
),
road_segs AS (
    SELECT entity_id AS road_id, geometry,
           unnest(CASE WHEN len(h3_res9) > 0 THEN h3_res9 WHEN h3_cell > 0 THEN [h3_cell] ELSE [0::BIGINT] END) AS h3_r9,
           COALESCE(name_norm_fr, '') AS r_fr, COALESCE(name_norm_nl, '') AS r_nl
    FROM tmp_master_entities
    WHERE entity_role = 'ROAD_SEGMENT' AND (COALESCE(name_norm_fr, '') != '' OR COALESCE(name_norm_nl, '') != '')
)
SELECT b.building_id, r.road_id AS addr_segment_id, ROUND(ST_Distance(b.geometry, r.geometry), 1)::DOUBLE AS addr_street_dist_m
FROM bld_st b
JOIN road_segs r
  ON b.h3_ring9 = r.h3_r9
 AND ((b.eff_fr != '' AND (b.eff_fr = r.r_fr OR b.eff_fr = r.r_nl)) OR (b.eff_nl != '' AND (b.eff_nl = r.r_nl OR b.eff_nl = r.r_fr)))
QUALIFY row_number() OVER (PARTITION BY b.building_id ORDER BY ST_Distance(b.geometry, r.geometry) ASC, r.road_id ASC) = 1;

INSERT INTO tmp_road_has_bld SELECT DISTINCT addr_segment_id FROM tmp_bld_addr_road WHERE addr_segment_id IS NOT NULL;

CREATE OR REPLACE TEMP TABLE tmp_buildings_final AS
WITH bld_reconciled AS (
    SELECT b.* EXCLUDE (best_pass, best_segment_id, facing_segment_ids),
        COALESCE(NULLIF(norm_lex(b.addresses[1].street_fr), ''), b.street_norm_fr, '') AS eff_fr, COALESCE(NULLIF(norm_lex(b.addresses[1].street_nl), ''), b.street_norm_nl, '') AS eff_nl,
        list_filter(b.facing_legs, lambda x: (COALESCE(NULLIF(norm_lex(b.addresses[1].street_fr), ''), b.street_norm_fr, '') != '' AND (x.r_fr = COALESCE(NULLIF(norm_lex(b.addresses[1].street_fr), ''), b.street_norm_fr, '') OR x.r_nl = COALESCE(NULLIF(norm_lex(b.addresses[1].street_fr), ''), b.street_norm_fr, ''))) OR (COALESCE(NULLIF(norm_lex(b.addresses[1].street_nl), ''), b.street_norm_nl, '') != '' AND (x.r_nl = COALESCE(NULLIF(norm_lex(b.addresses[1].street_nl), ''), b.street_norm_nl, '') OR x.r_fr = COALESCE(NULLIF(norm_lex(b.addresses[1].street_nl), ''), b.street_norm_nl, '')))) AS matched_legs,
        b.best_pass AS raw_best_pass, b.best_segment_id AS raw_best_seg_id, b.facing_segment_ids AS raw_facing_ids, ar.addr_segment_id, ar.addr_street_dist_m
    FROM tmp_buildings_enriched b LEFT JOIN tmp_bld_addr_road ar ON b.entity_id = ar.building_id
)
SELECT b.* EXCLUDE (eff_fr, eff_nl, matched_legs, raw_best_pass, raw_best_seg_id, raw_facing_ids, addr_segment_id, addr_street_dist_m),
    COALESCE(b.matched_legs[1].distance_pass, b.raw_best_pass)::INTEGER AS best_pass,
    COALESCE(b.matched_legs[1].segment_id, b.raw_best_seg_id, b.addr_segment_id)::VARCHAR AS best_segment_id,
    CASE WHEN len(b.raw_facing_ids) > 0 THEN b.raw_facing_ids WHEN b.addr_segment_id IS NOT NULL THEN [b.addr_segment_id]::VARCHAR[] ELSE []::VARCHAR[] END AS facing_segment_ids,
    CASE WHEN len(b.facing_legs) > 0 AND ((b.eff_fr = '' AND b.eff_nl = '') OR (len(b.matched_legs) > 0 AND b.matched_legs[1].segment_id = b.facing_legs[1].segment_id)) THEN 'ADEQUATE_DIRECT'
         WHEN len(b.facing_legs) > 1 AND len(b.matched_legs) > 0 THEN 'ADEQUATE_CORNER'
         WHEN len(b.facing_legs) > 0 AND b.facing_legs[1].class IN ('service', 'footway', 'pedestrian', 'cycleway') THEN 'DIVERGENT_SERVICE_ACCESS'
         WHEN len(b.facing_legs) > 0 THEN 'DIVERGENT_STREET_MISMATCH'
         WHEN b.addr_segment_id IS NOT NULL THEN 'SECOND_CURTAIN_ADDR_ONLY' ELSE 'ISOLATED_UNMATCHED' END AS topo_match_status,
    CASE WHEN b.primary_cat NOT IN ('<NULL>', 'unclassified', '') THEN b.primary_cat
         WHEN bpi.top_poi_domain = 'EDUCATION' THEN 'education' WHEN bpi.top_poi_domain = 'MEDICAL' THEN 'medical'
         WHEN bpi.top_poi_domain = 'RELIGIOUS' THEN 'religious' WHEN bpi.top_poi_domain = 'CIVIC_CULTURE' THEN 'civic'
         WHEN bpi.top_poi_domain = 'SPORT_RECREATION' THEN 'entertainment' WHEN bpi.top_poi_domain = 'TRANSPORT_HUB' THEN 'transportation'
         WHEN bpi.top_poi_cat IS NOT NULL THEN 'commercial' WHEN len(b.addresses) > 0 THEN 'residential' ELSE 'unclassified' END AS imputed_cat,
    COALESCE(bpi.pois, []::STRUCT(poi_id VARCHAR, name_fr VARCHAR, name_nl VARCHAR, basic_category VARCHAR, category VARCHAR, match_pass VARCHAR, match_score DOUBLE, match_distance_m DOUBLE, is_h3_fused BOOLEAN)[]) AS pois
FROM bld_reconciled b LEFT JOIN tmp_bld_poi_imputation bpi ON b.entity_id = bpi.building_id;

CREATE TABLE {out_atomic_table} AS
WITH default_flags AS (
    SELECT STRUCT_PACK(is_face_to_primary := FALSE, is_face_to_secondary := FALSE, is_face_to_tertiary := FALSE, is_face_to_residential := FALSE, is_facing_road_with_tram := FALSE, is_facing_road_with_bus := FALSE, has_pass_1 := FALSE, has_pass_2 := FALSE, has_pass_3 := FALSE, has_pass_4 := FALSE) AS empty_topo
),
unified_atomic AS (
    SELECT b.entity_id, 'BUILDING'::VARCHAR AS entity_role, b.theme, b.type, b.has_name, b.imputed_cat AS primary_cat, CASE WHEN b.secondary_cat NOT IN ('<NULL>', '') THEN b.secondary_cat ELSE b.imputed_cat END AS secondary_cat,
        b.semantic_domain, b.name, b.name_fr, b.name_nl, COALESCE(b.addresses[1].street_fr, b.street_fr) AS street_fr, COALESCE(b.addresses[1].street_nl, b.street_nl) AS street_nl, COALESCE(b.addresses[1].number, b.house_number) AS house_number, COALESCE(b.addresses[1].postcode, b.postcode) AS postcode,
        b.entity_id AS host_building_id, NULL::VARCHAR AS host_land_use_id, 'SELF'::VARCHAR AS host_target_type, 'SELF'::VARCHAR AS match_pass, 1.0::DOUBLE AS match_score, 0.0::DOUBLE AS match_distance_m, FALSE::BOOLEAN AS is_h3_fused,
        b.best_pass, b.best_segment_id, b.facing_segment_ids, b.topo_match_status, b.topo_flags, b.h3_cell, b.h3_res8, b.h3_res9, b.h3_res10
    FROM tmp_buildings_final b
    UNION ALL
    SELECT lu.entity_id, CASE WHEN ab.land_use_id IS NOT NULL THEN 'LAND_USE_ABSORBED' ELSE 'LAND_USE' END AS entity_role, lu.theme, lu.type, lu.has_name, lu.primary_cat, lu.secondary_cat, lu.semantic_domain, lu.name, lu.name_fr, lu.name_nl, lu.street_fr, lu.street_nl, lu.house_number, lu.postcode,
        NULL::VARCHAR AS host_building_id, lu.entity_id AS host_land_use_id, 'SELF'::VARCHAR AS host_target_type, 'SELF'::VARCHAR AS match_pass, 1.0::DOUBLE AS match_score, 0.0::DOUBLE AS match_distance_m, (ab.land_use_id IS NOT NULL)::BOOLEAN AS is_h3_fused,
        NULL::INTEGER AS best_pass, NULL::VARCHAR AS best_segment_id, []::VARCHAR[] AS facing_segment_ids, 'SELF'::VARCHAR AS topo_match_status, (SELECT empty_topo FROM default_flags) AS topo_flags, lu.h3_cell, lu.h3_res8, lu.h3_res9, lu.h3_res10
    FROM tmp_land_use lu LEFT JOIN tmp_absorbed_lu_ids ab ON lu.entity_id = ab.land_use_id
    UNION ALL
    SELECT a.entity_id, 'ADDRESS'::VARCHAR AS entity_role, a.theme, a.type, a.has_name, a.primary_cat, a.secondary_cat, a.semantic_domain, a.name, a.name_fr, a.name_nl, a.street_fr, a.street_nl, a.house_number, a.postcode,
        am.building_id AS host_building_id, NULL::VARCHAR AS host_land_use_id, CASE WHEN am.building_id IS NOT NULL THEN 'BUILDING' ELSE 'NONE' END AS host_target_type, COALESCE(am.match_pass, 'PASS_4_ORPHAN') AS match_pass, COALESCE(am.match_score, 0.0)::DOUBLE AS match_score, COALESCE(am.dist_m, -1.0)::DOUBLE AS match_distance_m,
        FALSE::BOOLEAN AS is_h3_fused, hb.best_pass, hb.best_segment_id, COALESCE(hb.facing_segment_ids, []::VARCHAR[]) AS facing_segment_ids, COALESCE(hb.topo_match_status, 'ISOLATED_UNMATCHED') AS topo_match_status, COALESCE(hb.topo_flags, (SELECT empty_topo FROM default_flags)) AS topo_flags, a.h3_cell, a.h3_res8, a.h3_res9, a.h3_res10
    FROM tmp_master_entities a LEFT JOIN tmp_addr_candidates am ON a.entity_id = am.address_id LEFT JOIN tmp_buildings_final hb ON am.building_id = hb.entity_id WHERE a.entity_role = 'ADDRESS'
    UNION ALL
    SELECT p.entity_id, p.entity_role, p.theme, p.type, p.has_name, p.primary_cat, p.secondary_cat, p.semantic_domain, p.name, p.name_fr, p.name_nl, COALESCE(p.street_fr, hb.addresses[1].street_fr) AS street_fr, COALESCE(p.street_nl, hb.addresses[1].street_nl) AS street_nl, COALESCE(p.house_number, hb.addresses[1].number) AS house_number, COALESCE(p.postcode, hb.addresses[1].postcode) AS postcode,
        bm.building_id AS host_building_id, lm.land_use_id AS host_land_use_id, CASE WHEN bm.building_id IS NOT NULL AND lm.land_use_id IS NOT NULL THEN 'BOTH' WHEN bm.building_id IS NOT NULL THEN 'BUILDING' WHEN lm.land_use_id IS NOT NULL THEN 'LAND_USE' ELSE 'NONE' END AS host_target_type, COALESCE(bm.match_pass, lm.match_pass, 'PASS_4_ORPHAN') AS match_pass, GREATEST(COALESCE(bm.match_score, 0.0), COALESCE(lm.match_score, 0.0))::DOUBLE AS match_score, CASE WHEN bm.dist_m IS NOT NULL AND lm.dist_m IS NOT NULL THEN LEAST(bm.dist_m, lm.dist_m) ELSE COALESCE(bm.dist_m, lm.dist_m, -1.0) END::DOUBLE AS match_distance_m,
        (COALESCE(bm.fuse_bld_h3, FALSE) OR COALESCE(lm.fuse_lu_h3, FALSE))::BOOLEAN AS is_h3_fused, hb.best_pass, hb.best_segment_id, COALESCE(hb.facing_segment_ids, []::VARCHAR[]) AS facing_segment_ids, COALESCE(hb.topo_match_status, CASE WHEN lm.land_use_id IS NOT NULL THEN 'SELF' ELSE 'ISOLATED_UNMATCHED' END) AS topo_match_status, COALESCE(hb.topo_flags, (SELECT empty_topo FROM default_flags)) AS topo_flags, p.h3_cell,
        list_sort(list_distinct(list_concat(list_concat(p.h3_res8, CASE WHEN COALESCE(bm.fuse_bld_h3, FALSE) THEN COALESCE(bm.bld_res8, []::BIGINT[]) ELSE []::BIGINT[] END), CASE WHEN COALESCE(lm.fuse_lu_h3, FALSE) THEN COALESCE(lm.lu_res8, []::BIGINT[]) ELSE []::BIGINT[] END)))::BIGINT[] AS h3_res8,
        list_sort(list_distinct(list_concat(list_concat(p.h3_res9, CASE WHEN COALESCE(bm.fuse_bld_h3, FALSE) THEN COALESCE(bm.bld_res9, []::BIGINT[]) ELSE []::BIGINT[] END), CASE WHEN COALESCE(lm.fuse_lu_h3, FALSE) THEN COALESCE(lm.lu_res9, []::BIGINT[]) ELSE []::BIGINT[] END)))::BIGINT[] AS h3_res9,
        list_sort(list_distinct(list_concat(list_concat(p.h3_res10, CASE WHEN COALESCE(bm.fuse_bld_h3, FALSE) THEN COALESCE(bm.bld_res10, []::BIGINT[]) ELSE []::BIGINT[] END), CASE WHEN COALESCE(lm.fuse_lu_h3, FALSE) THEN COALESCE(lm.lu_res10, []::BIGINT[]) ELSE []::BIGINT[] END)))::BIGINT[] AS h3_res10
    FROM tmp_master_entities p LEFT JOIN tmp_poi_bld_matches bm ON p.entity_id = bm.poi_id LEFT JOIN tmp_poi_lu_matches lm ON p.entity_id = lm.poi_id LEFT JOIN tmp_buildings_final hb ON bm.building_id = hb.entity_id WHERE p.entity_role IN ('POI', 'TRANSIT_STOP')
    UNION ALL
    SELECT r.entity_id, 'ROAD_SEGMENT'::VARCHAR AS entity_role, r.theme, r.type, r.has_name, r.primary_cat, r.secondary_cat, r.semantic_domain, r.name, r.name_fr, r.name_nl, r.street_fr, r.street_nl, r.house_number, r.postcode,
        NULL::VARCHAR AS host_building_id, NULL::VARCHAR AS host_land_use_id, CASE WHEN rb.segment_id IS NOT NULL THEN 'HAS_BUILDINGS' ELSE 'NO_BUILDING' END AS host_target_type, CASE WHEN rb.segment_id IS NOT NULL THEN 'SELF' ELSE 'PASS_4_ORPHAN' END AS match_pass, CASE WHEN rb.segment_id IS NOT NULL THEN 1.0 ELSE 0.0 END::DOUBLE AS match_score, CASE WHEN rb.segment_id IS NOT NULL THEN 0.0 ELSE -1.0 END::DOUBLE AS match_distance_m,
        FALSE::BOOLEAN AS is_h3_fused, NULL::INTEGER AS best_pass, NULL::VARCHAR AS best_segment_id, []::VARCHAR[] AS facing_segment_ids, CASE WHEN rb.segment_id IS NOT NULL THEN 'ADEQUATE_DIRECT' ELSE 'ISOLATED_UNMATCHED' END AS topo_match_status, (SELECT empty_topo FROM default_flags) AS topo_flags, r.h3_cell, r.h3_res8, r.h3_res9, r.h3_res10
    FROM tmp_master_entities r LEFT JOIN tmp_road_has_bld rb ON r.entity_id = rb.segment_id WHERE r.entity_role = 'ROAD_SEGMENT'
    UNION ALL
    SELECT w.entity_id, w.entity_role, w.theme, w.type, w.has_name, w.primary_cat, w.secondary_cat, w.semantic_domain, w.name, w.name_fr, w.name_nl, w.street_fr, w.street_nl, w.house_number, w.postcode,
        NULL::VARCHAR AS host_building_id, NULL::VARCHAR AS host_land_use_id, 'SELF'::VARCHAR AS host_target_type, 'SELF'::VARCHAR AS match_pass, 1.0::DOUBLE AS match_score, 0.0::DOUBLE AS match_distance_m, FALSE::BOOLEAN AS is_h3_fused,
        NULL::INTEGER AS best_pass, NULL::VARCHAR AS best_segment_id, []::VARCHAR[] AS facing_segment_ids, 'SELF'::VARCHAR AS topo_match_status, (SELECT empty_topo FROM default_flags) AS topo_flags, w.h3_cell, w.h3_res8, w.h3_res9, w.h3_res10
    FROM tmp_master_entities w WHERE w.entity_role IN ('WATER', 'TRANSIT_ROUTE')
)
SELECT u.entity_id::VARCHAR AS entity_id, u.entity_role::VARCHAR AS entity_role, u.theme::VARCHAR AS theme, u.type::VARCHAR AS type, COALESCE(u.has_name, FALSE)::BOOLEAN AS has_name, u.primary_cat::VARCHAR AS primary_cat, u.secondary_cat::VARCHAR AS secondary_cat, u.semantic_domain::VARCHAR AS semantic_domain, u.name::VARCHAR AS name, u.name_fr::VARCHAR AS name_fr, u.name_nl::VARCHAR AS name_nl, u.street_fr::VARCHAR AS street_fr, u.street_nl::VARCHAR AS street_nl, u.house_number::VARCHAR AS house_number, u.postcode::VARCHAR AS postcode, u.host_building_id::VARCHAR AS host_building_id, u.host_land_use_id::VARCHAR AS host_land_use_id, u.host_target_type::VARCHAR AS host_target_type, u.match_pass::VARCHAR AS match_pass, u.match_score::DOUBLE AS match_score, u.match_distance_m::DOUBLE AS match_distance_m, u.is_h3_fused::BOOLEAN AS is_h3_fused, u.best_pass::INTEGER AS best_pass, u.best_segment_id::VARCHAR AS best_segment_id, u.facing_segment_ids::VARCHAR[] AS facing_segment_ids, u.topo_match_status::VARCHAR AS topo_match_status, u.topo_flags,
    COALESCE(d.divisions, STRUCT_PACK(country := NULL, region_fr := NULL, region_nl := NULL, admin_fr := NULL, admin_nl := NULL, locality_fr := NULL, locality_nl := NULL, neighborhood_fr := NULL, neighborhood_nl := NULL)::STRUCT(country VARCHAR, region_fr VARCHAR, region_nl VARCHAR, admin_fr VARCHAR, admin_nl VARCHAR, locality_fr VARCHAR, locality_nl VARCHAR, neighborhood_fr VARCHAR, neighborhood_nl VARCHAR)) AS divisions,
    u.h3_cell::BIGINT AS h3_cell, u.h3_res8::BIGINT[] AS h3_res8, u.h3_res9::BIGINT[] AS h3_res9, u.h3_res10::BIGINT[] AS h3_res10
FROM unified_atomic u LEFT JOIN tmp_div_lookup d ON u.h3_cell = d.h3_cell ORDER BY u.h3_cell ASC, u.entity_role ASC, u.entity_id ASC;