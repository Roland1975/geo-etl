-- core/sql/build_pyramid_poles_nms/01_local_masses_and_ring3_scores.sql
-- VERSION ID: 01
-- [REG-VAL-08], [REG-SUPER-02], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] Weights non-address entities by raw/aff/loco and aggregates local cell masses across the 6 pyramid strata.

CREATE OR REPLACE TEMP TABLE tmp_pyramid_active_magnets AS
WITH raw_magnets AS (
    SELECT
        h3_res12::BIGINT AS h3_res12,
        COALESCE(NULLIF(h3_res11, 0), h3_to_parent_macro(h3_res12, 11))::BIGINT AS h3_res11,
        h3_to_parent_macro(h3_res12, 10)::BIGINT AS h3_res10,
        COALESCE(NULLIF(h3_res9, 0), h3_to_parent_macro(h3_res12, 9))::BIGINT AS h3_res9,
        COALESCE(NULLIF(h3_res8, 0), h3_to_parent_macro(h3_res12, 8))::BIGINT AS h3_res8
    FROM {magnet_index_expr}
    WHERE h3_res12 IS NOT NULL AND h3_res12 > 0
    UNION
    SELECT
        h3_res12::BIGINT AS h3_res12,
        COALESCE(NULLIF(h3_res11, 0), h3_to_parent_macro(h3_res12, 11))::BIGINT AS h3_res11,
        h3_to_parent_macro(h3_res12, 10)::BIGINT AS h3_res10,
        COALESCE(NULLIF(h3_res9, 0), h3_to_parent_macro(h3_res12, 9))::BIGINT AS h3_res9,
        h3_to_parent_macro(h3_res12, 8)::BIGINT AS h3_res8
    FROM {magnet_features_expr}
    WHERE h3_res12 IS NOT NULL AND h3_res12 > 0
)
SELECT h3_res12, FIRST(h3_res11) AS h3_res11, FIRST(h3_res10) AS h3_res10, FIRST(h3_res9) AS h3_res9, FIRST(h3_res8) AS h3_res8
FROM raw_magnets
GROUP BY 1;

CREATE OR REPLACE TEMP TABLE tmp_pyramid_weighted_entities AS
WITH active_brands AS (
    SELECT
        LOWER(TRIM(brand_pattern)) AS pat,
        '(^|[^a-z0-9à-ÿ])' || regexp_replace(LOWER(TRIM(brand_pattern)), '([.+*?^$()\[\]{}|\\])', '\\\1', 'g') || '($|[^a-z0-9à-ÿ])' AS rx,
        TRY_CAST(affluence_score AS DOUBLE) AS score,
        COALESCE(TRY_CAST(gravity_weight AS DOUBLE), 1.0) AS gw
    FROM tmp_cfg_brands_affluence_25
    WHERE LOWER(TRIM(enabled)) = 'true' AND TRIM(brand_pattern) != '<DEFAULT_NEUTRAL>'
),
distinct_labels AS (
    SELECT DISTINCT LOWER(TRIM(COALESCE(NULLIF(TRIM(name_fr), ''), NULLIF(TRIM(name_nl), ''), ''))) AS clean_label
    FROM {magnet_features_expr}
    WHERE entity_role != 'ADDRESS' AND COALESCE(h3_res12, 0) > 0
),
matched_labels AS (
    SELECT
        l.clean_label,
        FIRST(b.score ORDER BY length(b.pat) DESC, b.score DESC) AS matched_score,
        FIRST(b.gw ORDER BY length(b.pat) DESC, b.score DESC) AS matched_gw
    FROM distinct_labels l
    JOIN active_brands b ON l.clean_label != ''
      AND contains(l.clean_label, b.pat)
      AND regexp_matches(l.clean_label, b.rx)
      AND (l.clean_label = b.pat OR b.pat NOT IN ('di', 'paul', 'casa', 'action', 'boss', 'levi', 'circus', 'kik', 'netto'))
    GROUP BY 1
),
dedup_entities AS (
    SELECT
        f.entity_id::VARCHAR AS entity_id,
        f.entity_role::VARCHAR AS entity_role,
        f.tuple_slug::VARCHAR AS tuple_slug,
        TRIM(cfg.routing_stratum)::VARCHAR AS routing_stratum,
        TRIM(cfg.quota_group_slug)::VARCHAR AS quota_group_slug,
        f.h3_res12::BIGINT AS h3_res12,
        COALESCE(NULLIF(f.h3_res11, 0), h3_to_parent_macro(f.h3_res12, 11))::BIGINT AS h3_res11,
        h3_to_parent_macro(f.h3_res12, 10)::BIGINT AS h3_res10,
        COALESCE(NULLIF(f.h3_res9, 0), h3_to_parent_macro(f.h3_res12, 9))::BIGINT AS h3_res9,
        LOWER(TRIM(COALESCE(NULLIF(TRIM(f.name_fr), ''), NULLIF(TRIM(f.name_nl), ''), ''))) AS clean_label
    FROM {magnet_features_expr} f
    JOIN tmp_cfg_routing_tuples_25 cfg ON f.tuple_slug = TRIM(cfg.tuple_slug)
    WHERE f.entity_role != 'ADDRESS'
      AND COALESCE(f.h3_res12, 0) > 0
      AND TRIM(cfg.routing_stratum) != 'STRATUM_0_NON_ROUTED'
    QUALIFY row_number() OVER (
        PARTITION BY f.entity_id, f.tuple_slug
        ORDER BY COALESCE(f.dist_facade_m, 0.0) ASC, f.h3_res12 ASC
    ) = 1
)
SELECT
    d.entity_id, d.entity_role, d.tuple_slug, d.routing_stratum, d.quota_group_slug,
    d.h3_res12, d.h3_res11, d.h3_res10, d.h3_res9,
    1.0::DOUBLE AS w_raw,
    ROUND(COALESCE(m.matched_score, {score_neutral}) / {score_neutral}, 4)::DOUBLE AS w_aff,
    ROUND(COALESCE(m.matched_gw, 1.0), 4)::DOUBLE AS w_loco
FROM dedup_entities d
LEFT JOIN matched_labels m ON d.clean_label = m.clean_label;

CREATE OR REPLACE TEMP TABLE tmp_pyramid_cell_masses AS
SELECT 'nms_n1_retail_daily'::VARCHAR AS pole_stratum_slug, 11::SMALLINT AS h3_res, h3_res11::BIGINT AS cell_h3,
    COUNT(*)::INTEGER AS entity_cnt, ROUND(SUM(w_raw), 4)::DOUBLE AS local_raw, ROUND(SUM(w_aff), 4)::DOUBLE AS local_aff, ROUND(SUM(w_loco), 4)::DOUBLE AS local_loco
FROM tmp_pyramid_weighted_entities WHERE quota_group_slug IN ('nms_n1_retail_daily', 'supermarket_anchor', 'pharmacy') AND h3_res11 > 0 GROUP BY 3
UNION ALL
SELECT 'nms_n1_transit_hub_surface'::VARCHAR AS pole_stratum_slug, 11::SMALLINT AS h3_res, h3_res11::BIGINT AS cell_h3,
    COUNT(*)::INTEGER AS entity_cnt, ROUND(SUM(w_raw), 4)::DOUBLE AS local_raw, ROUND(SUM(w_aff), 4)::DOUBLE AS local_aff, ROUND(SUM(w_loco), 4)::DOUBLE AS local_loco
FROM tmp_pyramid_weighted_entities WHERE quota_group_slug IN ('nms_n1_transit_hub_surface', 'stop_bus_any', 'stop_tram_any') AND h3_res11 > 0 GROUP BY 3
UNION ALL
SELECT 'nms_n2_quarter_commercial'::VARCHAR AS pole_stratum_slug, 10::SMALLINT AS h3_res, h3_res10::BIGINT AS cell_h3,
    COUNT(*)::INTEGER AS entity_cnt, ROUND(SUM(w_raw), 4)::DOUBLE AS local_raw, ROUND(SUM(w_aff), 4)::DOUBLE AS local_aff, ROUND(SUM(w_loco), 4)::DOUBLE AS local_loco
FROM tmp_pyramid_weighted_entities WHERE quota_group_slug IN ('nms_n2_quarter_commercial', 'supermarket_anchor') AND h3_res10 > 0 GROUP BY 3
UNION ALL
SELECT 'nms_n2_health_care_local'::VARCHAR AS pole_stratum_slug, 10::SMALLINT AS h3_res, h3_res10::BIGINT AS cell_h3,
    COUNT(*)::INTEGER AS entity_cnt, ROUND(SUM(w_raw), 4)::DOUBLE AS local_raw, ROUND(SUM(w_aff), 4)::DOUBLE AS local_aff, ROUND(SUM(w_loco), 4)::DOUBLE AS local_loco
FROM tmp_pyramid_weighted_entities WHERE quota_group_slug IN ('nms_n2_health_care_local', 'pharmacy') AND h3_res10 > 0 GROUP BY 3
UNION ALL
SELECT 'nms_n2_leisure_green_culture'::VARCHAR AS pole_stratum_slug, 10::SMALLINT AS h3_res, h3_res10::BIGINT AS cell_h3,
    COUNT(*)::INTEGER AS entity_cnt, ROUND(SUM(w_raw), 4)::DOUBLE AS local_raw, ROUND(SUM(w_aff), 4)::DOUBLE AS local_aff, ROUND(SUM(w_loco), 4)::DOUBLE AS local_loco
FROM tmp_pyramid_weighted_entities WHERE quota_group_slug IN ('nms_n2_leisure_green_culture', 'major_park') AND h3_res10 > 0 GROUP BY 3
UNION ALL
SELECT 'nms_n3_urban_core_hub'::VARCHAR AS pole_stratum_slug, 9::SMALLINT AS h3_res, h3_res9::BIGINT AS cell_h3,
    COUNT(*)::INTEGER AS entity_cnt, ROUND(SUM(w_raw), 4)::DOUBLE AS local_raw, ROUND(SUM(w_aff), 4)::DOUBLE AS local_aff, ROUND(SUM(w_loco), 4)::DOUBLE AS local_loco
FROM tmp_pyramid_weighted_entities WHERE routing_stratum != 'STRATUM_0_NON_ROUTED' AND h3_res9 > 0 GROUP BY 3;
