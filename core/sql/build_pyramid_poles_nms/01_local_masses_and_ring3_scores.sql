-- core/sql/build_pyramid_poles_nms/01_local_masses_and_ring3_scores.sql
-- [REG-VAL-08], [REG-SUPER-02], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] Weights non-address entities by raw/aff/loco and aggregates local cell masses across the 6 pyramid strata.

CREATE OR REPLACE TEMP TABLE tmp_pyramid_active_magnets AS
WITH raw_magnets AS (
    SELECT h3_res12::BIGINT AS h3_res12, COALESCE(NULLIF(h3_res11, 0), h3_to_parent_macro(h3_res12, 11))::BIGINT AS h3_res11,
        h3_to_parent_macro(h3_res12, 10)::BIGINT AS h3_res10, COALESCE(NULLIF(h3_res9, 0), h3_to_parent_macro(h3_res12, 9))::BIGINT AS h3_res9,
        COALESCE(NULLIF(h3_res8, 0), h3_to_parent_macro(h3_res12, 8))::BIGINT AS h3_res8
    FROM {magnet_index_expr} WHERE h3_res12 IS NOT NULL AND h3_res12 > 0
    UNION
    SELECT h3_res12::BIGINT AS h3_res12, COALESCE(NULLIF(h3_res11, 0), h3_to_parent_macro(h3_res12, 11))::BIGINT AS h3_res11,
        h3_to_parent_macro(h3_res12, 10)::BIGINT AS h3_res10, COALESCE(NULLIF(h3_res9, 0), h3_to_parent_macro(h3_res12, 9))::BIGINT AS h3_res9,
        h3_to_parent_macro(h3_res12, 8)::BIGINT AS h3_res8
    FROM {magnet_features_expr} WHERE h3_res12 IS NOT NULL AND h3_res12 > 0
)
SELECT h3_res12, FIRST(h3_res11 ORDER BY h3_res11 ASC) AS h3_res11, FIRST(h3_res10 ORDER BY h3_res10 ASC) AS h3_res10, FIRST(h3_res9 ORDER BY h3_res9 ASC) AS h3_res9, FIRST(h3_res8 ORDER BY h3_res8 ASC) AS h3_res8
FROM raw_magnets GROUP BY 1;

CREATE OR REPLACE TEMP TABLE tmp_pyramid_weighted_entities AS
WITH active_brands AS (
    SELECT LOWER(TRIM(brand_pattern)) AS pat,
        '(^|[^a-z0-9ßà-ÿœ])' || regexp_replace(LOWER(TRIM(brand_pattern)), '([.+*?^$()\[\]{}|\\])', '\\\1', 'g') || '($|[^a-z0-9ßà-ÿœ])' AS rx,
        CAST(TRIM(affluence_score) AS DOUBLE) AS score, CAST(TRIM(gravity_weight) AS DOUBLE) AS gw,
        UPPER(TRIM(brand_kind)) AS bkind, TRIM(fallback_basic_category) AS fb_bc, (LOWER(TRIM(requires_brand_or_exact)) = 'true') AS req_exact
    FROM tmp_cfg_brands_affluence_25 WHERE LOWER(TRIM(enabled)) = 'true' AND TRIM(brand_pattern) != '*'
),
distinct_labels AS (
    SELECT LOWER(TRIM(COALESCE(NULLIF(TRIM(name_fr), ''), NULLIF(TRIM(name_nl), ''), ''))) AS clean_label,
        COALESCE(primary_cat, 'unclassified')::VARCHAR AS primary_cat, BOOL_OR(COALESCE(has_explicit_brand, FALSE)) AS has_explicit_brand
    FROM {magnet_features_expr} WHERE entity_role != 'ADDRESS' AND COALESCE(h3_res12, 0) > 0 GROUP BY 1, 2
),
matched_labels AS (
    SELECT l.clean_label, l.primary_cat,
        FIRST(b.score ORDER BY length(b.pat) DESC, b.score DESC, b.pat ASC) AS matched_score,
        FIRST(b.gw ORDER BY length(b.pat) DESC, b.score DESC, b.pat ASC) AS matched_gw,
        FIRST(b.bkind ORDER BY length(b.pat) DESC, b.score DESC, b.pat ASC) AS matched_kind
    FROM distinct_labels l JOIN active_brands b ON l.clean_label != ''
      AND contains(l.clean_label, b.pat) AND regexp_matches(l.clean_label, b.rx)
      AND (NOT b.req_exact OR l.has_explicit_brand OR l.clean_label = b.pat OR l.primary_cat = b.fb_bc)
    GROUP BY 1, 2
),
dedup_entities AS (
    SELECT f.entity_id::VARCHAR AS entity_id, f.entity_role::VARCHAR AS entity_role,
        COALESCE(f.primary_cat, 'unclassified')::VARCHAR AS primary_cat, f.tuple_slug::VARCHAR AS tuple_slug,
        TRIM(cfg.routing_stratum)::VARCHAR AS routing_stratum, TRIM(cfg.quota_group_slug)::VARCHAR AS quota_group_slug,
        f.h3_res12::BIGINT AS h3_res12, COALESCE(NULLIF(f.h3_res11, 0), h3_to_parent_macro(f.h3_res12, 11))::BIGINT AS h3_res11,
        h3_to_parent_macro(f.h3_res12, 10)::BIGINT AS h3_res10, COALESCE(NULLIF(f.h3_res9, 0), h3_to_parent_macro(f.h3_res12, 9))::BIGINT AS h3_res9,
        LOWER(TRIM(COALESCE(NULLIF(TRIM(f.name_fr), ''), NULLIF(TRIM(f.name_nl), ''), ''))) AS clean_label,
        NULLIF(TRIM(regexp_replace(strip_accents(REPLACE(LOWER(TRIM(COALESCE(NULLIF(TRIM(f.name_fr), ''), NULLIF(TRIM(f.name_nl), ''), ''))), 'ß', 'ss')), '[^a-z0-9]+', ' ', 'g')), '') AS norm_lbl
    FROM {magnet_features_expr} f JOIN tmp_cfg_routing_tuples_25 cfg ON f.tuple_slug = TRIM(cfg.tuple_slug)
    WHERE f.entity_role != 'ADDRESS' AND COALESCE(f.h3_res12, 0) > 0 AND TRIM(cfg.routing_stratum) != 'STRATUM_0_NON_ROUTED'
    QUALIFY row_number() OVER (PARTITION BY f.entity_id, f.tuple_slug ORDER BY COALESCE(f.dist_facade_m, 0.0) ASC, f.h3_res12 ASC) = 1
),
joined_entities AS (
    SELECT d.*, m.matched_score, m.matched_gw, m.matched_kind,
        COALESCE(cb.is_chain, cn.is_chain, FALSE) AS cat_is_chain,
        COALESCE(cb.occurrence_count, cn.occurrence_count, 0) AS cat_occ,
        COALESCE(cb.n_countries, cn.n_countries, 0) AS cat_n_countries,
        LOWER(COALESCE(cb.norm_name, cn.norm_name, '')) AS eff_norm,
        COALESCE(m.matched_kind, cb.inferred_brand_kind, cn.inferred_brand_kind, 'SERVICE_UTILITY')::VARCHAR AS eff_kind
    FROM dedup_entities d LEFT JOIN matched_labels m ON d.clean_label = m.clean_label AND d.primary_cat = m.primary_cat
    LEFT JOIN tmp_ov_poi_brand_catalog_25 cb ON (CASE WHEN d.entity_role = 'POI' THEN 'bp:' || d.norm_lbl END) = cb.brand_key
    LEFT JOIN tmp_ov_poi_brand_catalog_25 cn ON (CASE WHEN d.entity_role = 'POI' THEN 'nm:' || d.norm_lbl END) = cn.brand_key
)
SELECT entity_id, entity_role, tuple_slug, routing_stratum, quota_group_slug,
    h3_res12, h3_res11, h3_res10, h3_res9, 1.0::DOUBLE AS w_raw,
    ROUND(COALESCE(matched_score, {score_neutral}) / {score_neutral}, 4)::DOUBLE AS w_aff,
    ROUND(CASE
        WHEN matched_gw IS NOT NULL THEN CASE WHEN matched_kind IN ('PARCEL_LOCKER', 'EV_CHARGING', 'ATM_KIOSK', 'BETTING_GAMBLING') THEN LEAST(matched_gw, 0.20) ELSE matched_gw END
        WHEN entity_role != 'POI' THEN 1.0
        WHEN eff_kind IN ('PARCEL_LOCKER', 'EV_CHARGING', 'ATM_KIOSK', 'BETTING_GAMBLING') OR primary_cat IN ('ev_charging_station', 'atm', 'photo_booth', 'casino', 'betting_agency', 'gambling_and_betting') OR regexp_matches(eff_norm, '{util_excl_rx}') THEN 0.20
        WHEN cat_is_chain AND cat_occ >= 20 AND cat_n_countries >= 1 AND eff_kind IN ('RETAIL_LOCOMOTIVE', 'HOSPITALITY_CHAIN') AND primary_cat IN ({eligible_loco_cats_in}) THEN 1.15
        ELSE 1.0
    END, 4)::DOUBLE AS w_loco
FROM joined_entities;

CREATE OR REPLACE TEMP TABLE tmp_pyramid_cell_masses AS
WITH RECURSIVE ps_split(pole_stratum_slug, h3_res, qg, rest) AS (
    SELECT TRIM(pole_stratum_slug)::VARCHAR, CAST(TRIM(h3_res) AS SMALLINT), TRIM(split_part(TRIM(input_quota_groups_pipe), '|', 1)),
        CASE WHEN contains(TRIM(input_quota_groups_pipe), '|') THEN substr(TRIM(input_quota_groups_pipe), strpos(TRIM(input_quota_groups_pipe), '|') + 1) ELSE '' END
    FROM tmp_cfg_pyramid_strata_25 WHERE LOWER(TRIM(enabled)) = 'true' AND TRIM(input_quota_groups_pipe) != '*'
    UNION ALL
    SELECT pole_stratum_slug, h3_res, TRIM(split_part(rest, '|', 1)), CASE WHEN contains(rest, '|') THEN substr(rest, strpos(rest, '|') + 1) ELSE '' END
    FROM ps_split WHERE rest != ''
),
ps_wild AS (
    SELECT DISTINCT TRIM(ps.pole_stratum_slug)::VARCHAR AS pole_stratum_slug, CAST(TRIM(ps.h3_res) AS SMALLINT) AS h3_res, dq.quota_group_slug
    FROM (SELECT DISTINCT quota_group_slug, 1 AS _k FROM tmp_pyramid_weighted_entities) dq
    JOIN (SELECT pole_stratum_slug, h3_res, 1 AS _k FROM tmp_cfg_pyramid_strata_25 WHERE LOWER(TRIM(enabled)) = 'true' AND TRIM(input_quota_groups_pipe) = '*') ps ON dq._k = ps._k
),
ps_map AS (SELECT DISTINCT pole_stratum_slug, h3_res, qg AS quota_group_slug FROM ps_split WHERE qg != '' UNION SELECT * FROM ps_wild)
SELECT ps.pole_stratum_slug, ps.h3_res,
    (CASE ps.h3_res WHEN 11 THEN w.h3_res11 WHEN 10 THEN w.h3_res10 ELSE w.h3_res9 END)::BIGINT AS cell_h3,
    COUNT(*)::INTEGER AS entity_cnt, ROUND(SUM(w.w_raw), 4)::DOUBLE AS local_raw,
    ROUND(SUM(w.w_aff), 4)::DOUBLE AS local_aff, ROUND(SUM(w.w_loco), 4)::DOUBLE AS local_loco
FROM tmp_pyramid_weighted_entities w JOIN ps_map ps ON w.quota_group_slug = ps.quota_group_slug
WHERE (CASE ps.h3_res WHEN 11 THEN w.h3_res11 WHEN 10 THEN w.h3_res10 ELSE w.h3_res9 END) > 0 GROUP BY 1, 2, 3;
