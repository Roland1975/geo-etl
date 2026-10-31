-- core/sql/super_entity/07_reconcile_buildings.sql
-- VERSION ID: 01
-- [REG-SUPER-01] & [GLOBAL-ARC-50] Reconciles Face-to-Face vs Address street via H3 Res 9 Ring 1 EQUI-JOIN (topo_match_status).

CREATE OR REPLACE TEMP TABLE tmp_absorbed_lu_ids AS SELECT DISTINCT land_use_id FROM tmp_poi_lu_matches WHERE fuse_lu_h3 = TRUE;

CREATE OR REPLACE TEMP TABLE tmp_bld_poi_imputation AS
SELECT bm.building_id, FIRST(p.primary_cat ORDER BY bm.match_score DESC, bm.dist_m ASC, p.entity_id ASC) AS top_poi_cat, FIRST(p.semantic_domain ORDER BY bm.match_score DESC, bm.dist_m ASC, p.entity_id ASC) AS top_poi_domain,
    list(STRUCT_PACK(poi_id := p.entity_id, name_fr := p.name_fr, name_nl := p.name_nl, basic_category := p.primary_cat, category := p.secondary_cat, match_pass := bm.match_pass, match_score := bm.match_score, match_distance_m := bm.dist_m, is_h3_fused := bm.fuse_bld_h3) ORDER BY bm.match_score DESC, p.entity_id ASC) AS pois
FROM tmp_poi_bld_matches bm JOIN tmp_master_entities p ON bm.poi_id = p.entity_id GROUP BY bm.building_id;

CREATE OR REPLACE TEMP TABLE tmp_lu_poi_agg AS
SELECT lm.land_use_id, list(STRUCT_PACK(poi_id := p.entity_id, name_fr := p.name_fr, name_nl := p.name_nl, basic_category := p.primary_cat, category := p.secondary_cat, match_pass := lm.match_pass, match_score := lm.match_score, match_distance_m := lm.dist_m, is_h3_fused := lm.fuse_lu_h3) ORDER BY lm.match_score DESC, p.entity_id ASC) AS pois
FROM tmp_poi_lu_matches lm JOIN tmp_master_entities p ON lm.poi_id = p.entity_id GROUP BY lm.land_use_id;

CREATE OR REPLACE TEMP TABLE tmp_bld_addr_road AS
WITH bld_st AS (
    SELECT entity_id AS building_id, geometry, unnest(CASE WHEN h3_cell > 0 THEN h3_grid_disk_udf(h3_cell, 1) ELSE [0::BIGINT] END) AS h3_ring9,
           COALESCE(NULLIF(norm_lex(addresses[1].street_fr), ''), street_norm_fr, '') AS eff_fr, COALESCE(NULLIF(norm_lex(addresses[1].street_nl), ''), street_norm_nl, '') AS eff_nl
    FROM tmp_buildings_enriched WHERE len(facing_legs) = 0 AND (COALESCE(NULLIF(norm_lex(addresses[1].street_fr), ''), street_norm_fr, '') != '' OR COALESCE(NULLIF(norm_lex(addresses[1].street_nl), ''), street_norm_nl, '') != '')
),
road_segs AS (
    SELECT entity_id AS road_id, geometry, unnest(CASE WHEN len(h3_res9) > 0 THEN h3_res9 WHEN h3_cell > 0 THEN [h3_cell] ELSE [0::BIGINT] END) AS h3_r9, COALESCE(name_norm_fr, '') AS r_fr, COALESCE(name_norm_nl, '') AS r_nl
    FROM tmp_master_entities WHERE entity_role = 'ROAD_SEGMENT' AND (COALESCE(name_norm_fr, '') != '' OR COALESCE(name_norm_nl, '') != '')
)
SELECT b.building_id, r.road_id AS addr_segment_id, ROUND(ST_Distance(b.geometry, r.geometry), 1)::DOUBLE AS addr_street_dist_m
FROM bld_st b JOIN road_segs r ON b.h3_ring9 = r.h3_r9 AND ((b.eff_fr != '' AND (b.eff_fr = r.r_fr OR b.eff_fr = r.r_nl)) OR (b.eff_nl != '' AND (b.eff_nl = r.r_nl OR b.eff_nl = r.r_fr)))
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
    COALESCE(b.matched_legs[1].distance_pass, b.raw_best_pass)::INTEGER AS best_pass, COALESCE(b.matched_legs[1].segment_id, b.raw_best_seg_id, b.addr_segment_id)::VARCHAR AS best_segment_id,
    CASE WHEN len(b.raw_facing_ids) > 0 THEN b.raw_facing_ids WHEN b.addr_segment_id IS NOT NULL THEN [b.addr_segment_id]::VARCHAR[] ELSE []::VARCHAR[] END AS facing_segment_ids,
    CASE WHEN len(b.facing_legs) > 0 AND ((b.eff_fr = '' AND b.eff_nl = '') OR (len(b.matched_legs) > 0 AND b.matched_legs[1].segment_id = b.facing_legs[1].segment_id)) THEN 'ADEQUATE_DIRECT' WHEN len(b.facing_legs) > 1 AND len(b.matched_legs) > 0 THEN 'ADEQUATE_CORNER' WHEN len(b.facing_legs) > 0 AND b.facing_legs[1].class IN ('service', 'footway', 'pedestrian', 'cycleway') THEN 'DIVERGENT_SERVICE_ACCESS' WHEN len(b.facing_legs) > 0 THEN 'DIVERGENT_STREET_MISMATCH' WHEN b.addr_segment_id IS NOT NULL THEN 'SECOND_CURTAIN_ADDR_ONLY' ELSE 'ISOLATED_UNMATCHED' END AS topo_match_status,
    CASE WHEN b.primary_cat NOT IN ('<NULL>', 'unclassified', '') THEN b.primary_cat WHEN bpi.top_poi_domain = 'EDUCATION' THEN 'education' WHEN bpi.top_poi_domain = 'MEDICAL' THEN 'medical' WHEN bpi.top_poi_domain = 'RELIGIOUS' THEN 'religious' WHEN bpi.top_poi_domain = 'CIVIC_CULTURE' THEN 'civic' WHEN bpi.top_poi_domain = 'SPORT_RECREATION' THEN 'entertainment' WHEN bpi.top_poi_domain = 'TRANSPORT_HUB' THEN 'transportation' WHEN bpi.top_poi_cat IS NOT NULL THEN 'commercial' WHEN len(b.addresses) > 0 THEN 'residential' ELSE 'unclassified' END AS imputed_cat,
    COALESCE(bpi.pois, []::STRUCT(poi_id VARCHAR, name_fr VARCHAR, name_nl VARCHAR, basic_category VARCHAR, category VARCHAR, match_pass VARCHAR, match_score DOUBLE, match_distance_m DOUBLE, is_h3_fused BOOLEAN)[]) AS pois
FROM bld_reconciled b LEFT JOIN tmp_bld_poi_imputation bpi ON b.entity_id = bpi.building_id;