-- core/sql/build_wide_feature_table_res12/04_prepare_res9_targets.sql
-- [REG-WIDE-01], [REG-VAL-12], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] Uncensored K=inf Res 10/9/8 target catalog split into single-cell (n_tgt=1) and multi-cell (n_tgt>1) tables.

CREATE OR REPLACE TEMP TABLE tmp_wide12_res9_base AS
WITH hyg_guarded AS (
    SELECT DISTINCT TRIM(h.tuple_slug) AS tuple_slug FROM tmp_cfg_targets_0d_hygiene_52 h
    WHERE LOWER(TRIM(h.enabled)) = 'true' AND LOWER(TRIM(h.guard_in_wide_res12)) = 'true'
),
nms_poles AS (
    SELECT p.pole_id::VARCHAR AS entity_id, p.pole_stratum_slug::VARCHAR AS tuple_slug,
        h3_to_parent_macro(p.target_res11, 10)::BIGINT AS target_res10,
        COALESCE(NULLIF(p.target_res9, 0), h3_to_parent_macro(p.target_res11, 9))::BIGINT AS target_res9,
        GREATEST(1, COALESCE(p.entity_count_in_ring3, 1))::INTEGER AS entity_weight, TRUE::BOOLEAN AS is_nms_pole
    FROM {elected_poles_expr} p WHERE p.target_res11 > 0
    UNION ALL
    SELECT t.entity_id::VARCHAR AS entity_id, t.tuple_slug::VARCHAR AS tuple_slug,
        h3_to_parent_macro(t.target_res11, 10)::BIGINT AS target_res10,
        COALESCE(NULLIF(t.target_res9, 0), h3_to_parent_macro(t.target_res11, 9))::BIGINT AS target_res9,
        1::INTEGER AS entity_weight, TRUE::BOOLEAN AS is_nms_pole
    FROM {targets_0d_expr} t WHERE t.entity_role = 'NMS_POLE' AND NOT EXISTS (SELECT 1 FROM {elected_poles_expr})
),
all_r9_entities AS (
    SELECT h3_to_parent_macro(target_res11, 10)::BIGINT AS target_res10, COALESCE(NULLIF(target_res9, 0), h3_to_parent_macro(target_res11, 9))::BIGINT AS target_res9,
        tuple_slug::VARCHAR AS tuple_slug, entity_id::VARCHAR AS entity_id, 1::INTEGER AS entity_weight, FALSE::BOOLEAN AS is_nms_pole
    FROM {targets_0d_expr} WHERE entity_role != 'NMS_POLE'
    UNION ALL
    SELECT h3_to_parent_macro(target_res11, 10)::BIGINT, COALESCE(NULLIF(target_res9, 0), h3_to_parent_macro(target_res11, 9))::BIGINT, tuple_slug::VARCHAR, entity_id::VARCHAR, 1::INTEGER, FALSE::BOOLEAN
    FROM {targets_1d_expr}
    UNION ALL
    SELECT h3_to_parent_macro(anchor_res11, 10)::BIGINT, COALESCE(NULLIF(target_res9, 0), h3_to_parent_macro(anchor_res11, 9))::BIGINT, tuple_slug::VARCHAR, entity_id::VARCHAR, 1::INTEGER, FALSE::BOOLEAN
    FROM {targets_2d_s1_expr}
    UNION ALL
    SELECT h3_to_parent_macro(anchor_res11, 10)::BIGINT, COALESCE(NULLIF(target_res9, 0), h3_to_parent_macro(anchor_res11, 9))::BIGINT, tuple_slug::VARCHAR, entity_id::VARCHAR, 1::INTEGER, FALSE::BOOLEAN
    FROM {targets_2d_sn_expr}
    UNION ALL
    SELECT h3_to_parent_macro(f.h3_res12, 10)::BIGINT, COALESCE(NULLIF(f.h3_res9, 0), h3_to_parent_macro(f.h3_res12, 9))::BIGINT, f.tuple_slug::VARCHAR, f.entity_id::VARCHAR, 1::INTEGER, FALSE::BOOLEAN
    FROM {magnet_features_expr} f WHERE f.h3_res12 > 0 AND NOT EXISTS (SELECT 1 FROM {targets_0d_expr}) AND f.tuple_slug NOT IN (SELECT tuple_slug FROM hyg_guarded)
    UNION ALL
    SELECT target_res10, target_res9, tuple_slug, entity_id, entity_weight, is_nms_pole FROM nms_poles
    UNION ALL
    SELECT h3_to_parent_macro(f.h3_res12, 10)::BIGINT, COALESCE(NULLIF(f.h3_res9, 0), h3_to_parent_macro(f.h3_res12, 9))::BIGINT, f.tuple_slug::VARCHAR, f.entity_id::VARCHAR, 1::INTEGER, FALSE::BOOLEAN
    FROM {magnet_features_expr} f JOIN tmp_cfg_routing_tuples_52 rt ON f.tuple_slug = TRIM(rt.tuple_slug)
    WHERE f.h3_res12 > 0 AND TRIM(rt.routing_stratum) IN ('STRATUM_1_PROXIMITY_R11', 'STRATUM_2_QUARTER_R10', 'STRATUM_3_CATCHMENT_R9')
      AND (f.tuple_slug NOT IN (SELECT tuple_slug FROM hyg_guarded) OR f.entity_id IN (SELECT entity_id FROM {targets_0d_expr}))
),
dedup_r9 AS (
    SELECT target_res10, target_res9, tuple_slug, entity_id, MAX(entity_weight)::INTEGER AS entity_weight, BOOL_OR(is_nms_pole) AS is_nms_pole,
        DENSE_RANK() OVER (ORDER BY entity_id ASC)::INTEGER AS entity_idx
    FROM all_r9_entities WHERE target_res9 IS NOT NULL AND target_res9 > 0 AND entity_id IS NOT NULL GROUP BY 1, 2, 3, 4
),
indiv_links AS (
    SELECT de.target_res10, de.target_res9, st.slug_idx::SMALLINT AS slug_idx, de.entity_idx, de.entity_weight
    FROM dedup_r9 de JOIN tmp_wide12_selected_tuples st ON de.tuple_slug = st.tuple_slug AND st.feature_kind = 'INDIVIDUAL_TUPLE' AND st.emit_individual_iso_cols
),
macro_links AS (
    SELECT de.target_res10, de.target_res9, st_m.slug_idx::SMALLINT AS slug_idx, de.entity_idx, 1::INTEGER AS entity_weight
    FROM dedup_r9 de
    JOIN tmp_cfg_wide_isochrone_tuples_52 cfg ON de.tuple_slug = TRIM(cfg.tuple_slug)
    JOIN tmp_wide12_selected_tuples st_m ON st_m.feature_kind = 'MACRO_GROUP' AND st_m.emit_individual_iso_cols AND NOT de.is_nms_pole
     AND st_m.tuple_slug = TRIM(cfg.macro_feature_group)
),
merged_r9 AS (
    SELECT target_res10, target_res9, slug_idx, entity_idx, MAX(entity_weight)::INTEGER AS entity_weight
    FROM (SELECT * FROM indiv_links UNION ALL SELECT * FROM macro_links) GROUP BY 1, 2, 3, 4
),
by_res AS (
    SELECT 10::SMALLINT AS target_res, target_res10::BIGINT AS target_h3, slug_idx, entity_idx, MAX(entity_weight)::INTEGER AS entity_weight
    FROM merged_r9 WHERE target_res10 > 0 GROUP BY 1, 2, 3, 4
    UNION ALL
    SELECT 9::SMALLINT AS target_res, target_res9::BIGINT AS target_h3, slug_idx, entity_idx, MAX(entity_weight)::INTEGER AS entity_weight
    FROM merged_r9 WHERE target_res9 > 0 GROUP BY 1, 2, 3, 4
    UNION ALL
    SELECT 8::SMALLINT AS target_res, h3_to_parent_macro(target_res9, 8)::BIGINT AS target_h3, slug_idx, entity_idx, MAX(entity_weight)::INTEGER AS entity_weight
    FROM merged_r9 WHERE target_res9 > 0 GROUP BY 1, 2, 3, 4
)
SELECT target_res, target_h3, slug_idx, entity_idx, entity_weight,
    COUNT(*) OVER (PARTITION BY target_res, slug_idx, entity_idx)::INTEGER AS n_tgt
FROM by_res;

CREATE OR REPLACE TEMP TABLE tmp_wide12_tgt_single_agg AS
SELECT target_res::SMALLINT AS target_res, target_h3::BIGINT AS target_h3, slug_idx::SMALLINT AS slug_idx, SUM(entity_weight)::INTEGER AS cnt_weight
FROM tmp_wide12_res9_base WHERE n_tgt = 1 GROUP BY 1, 2, 3 ORDER BY target_res ASC, target_h3 ASC, slug_idx ASC;

CREATE OR REPLACE TEMP TABLE tmp_wide12_tgt_single_r10 AS SELECT target_h3, slug_idx, cnt_weight FROM tmp_wide12_tgt_single_agg WHERE target_res = 10;
CREATE OR REPLACE TEMP TABLE tmp_wide12_tgt_single_r9 AS SELECT target_h3, slug_idx, cnt_weight FROM tmp_wide12_tgt_single_agg WHERE target_res = 9;
CREATE OR REPLACE TEMP TABLE tmp_wide12_tgt_single_r8 AS SELECT target_h3, slug_idx, cnt_weight FROM tmp_wide12_tgt_single_agg WHERE target_res = 8;

CREATE OR REPLACE TEMP TABLE tmp_wide12_tgt_multi_ent AS
SELECT target_res::SMALLINT AS target_res, target_h3::BIGINT AS target_h3, slug_idx::SMALLINT AS slug_idx, entity_idx::INTEGER AS entity_idx, entity_weight::INTEGER AS entity_weight
FROM tmp_wide12_res9_base WHERE n_tgt > 1 ORDER BY target_res ASC, target_h3 ASC, slug_idx ASC, entity_idx ASC;

CREATE OR REPLACE TEMP VIEW tmp_wide12_res9_single_agg AS
SELECT target_h3 AS target_res9, slug_idx, cnt_weight FROM tmp_wide12_tgt_single_agg WHERE target_res = 9;

CREATE OR REPLACE TEMP VIEW tmp_wide12_res9_multi_ent AS
SELECT target_h3 AS target_res9, slug_idx, entity_idx, entity_weight FROM tmp_wide12_tgt_multi_ent WHERE target_res = 9;

DROP TABLE IF EXISTS tmp_wide12_res9_base;
