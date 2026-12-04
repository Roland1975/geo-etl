-- core/sql/build_pyramid_poles_nms/02_nms_election_and_origin_attach.sql
-- [REG-VAL-08], [GLOBAL-ARC-10], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50] Ring-3 radial decay scores, NMS (k=3) election under Adaptive Dual Threshold & Origin Res 11 attachment.

CREATE OR REPLACE TEMP TABLE tmp_pyramid_ring3_scores AS
SELECT m.pole_stratum_slug::VARCHAR AS pole_stratum_slug, m.h3_res::SMALLINT AS h3_res, r.center_cell::BIGINT AS cell_h3, h3_to_parent_macro(r.center_cell, 8)::BIGINT AS h3_res8,
    COALESCE(MAX(m.entity_cnt) FILTER (WHERE r.ring_dist = 0), 0)::INTEGER AS local_entity_cnt, SUM(m.entity_cnt)::INTEGER AS entity_count_in_ring3,
    ROUND(COALESCE(MAX(m.local_raw) FILTER (WHERE r.ring_dist = 0), 0.0), 4)::DOUBLE AS local_raw, ROUND(COALESCE(MAX(m.local_aff) FILTER (WHERE r.ring_dist = 0), 0.0), 4)::DOUBLE AS local_aff, ROUND(COALESCE(MAX(m.local_loco) FILTER (WHERE r.ring_dist = 0), 0.0), 4)::DOUBLE AS local_loco,
    ROUND(SUM(m.local_raw * CAST(SPLIT_PART(TRIM(cfg.ring_weights_pipe), '|', r.ring_dist + 1) AS DOUBLE)), 4)::DOUBLE AS r3_score_raw,
    ROUND(SUM(m.local_aff * CAST(SPLIT_PART(TRIM(cfg.ring_weights_pipe), '|', r.ring_dist + 1) AS DOUBLE)), 4)::DOUBLE AS r3_score_aff,
    ROUND(SUM(m.local_loco * CAST(SPLIT_PART(TRIM(cfg.ring_weights_pipe), '|', r.ring_dist + 1) AS DOUBLE)), 4)::DOUBLE AS r3_score_loco
FROM tmp_ring3_expansion_pairs r JOIN tmp_pyramid_cell_masses m ON r.neighbor_cell = m.cell_h3 JOIN tmp_cfg_pyramid_strata_25 cfg ON m.pole_stratum_slug = TRIM(cfg.pole_stratum_slug) GROUP BY 1, 2, 3, 4;

CREATE OR REPLACE TABLE {out_pyramid_scores_table} AS
WITH r11_piv AS (
    SELECT cell_h3, COALESCE(MAX(r3_score_raw) FILTER (WHERE pole_stratum_slug = 'nms_n1_retail_daily'), 0.0) AS n1_ret_raw, COALESCE(MAX(r3_score_aff) FILTER (WHERE pole_stratum_slug = 'nms_n1_retail_daily'), 0.0) AS n1_ret_aff,
        COALESCE(MAX(r3_score_loco) FILTER (WHERE pole_stratum_slug = 'nms_n1_retail_daily'), 0.0) AS n1_ret_loco, COALESCE(MAX(r3_score_loco) FILTER (WHERE pole_stratum_slug = 'nms_n1_transit_hub_surface'), 0.0) AS n1_trn_loco
    FROM tmp_pyramid_ring3_scores WHERE h3_res = 11 GROUP BY 1
),
r10_piv AS (
    SELECT cell_h3, COALESCE(MAX(r3_score_raw) FILTER (WHERE pole_stratum_slug = 'nms_n2_quarter_commercial'), 0.0) AS n2_com_raw, COALESCE(MAX(r3_score_aff) FILTER (WHERE pole_stratum_slug = 'nms_n2_quarter_commercial'), 0.0) AS n2_com_aff,
        COALESCE(MAX(r3_score_loco) FILTER (WHERE pole_stratum_slug = 'nms_n2_quarter_commercial'), 0.0) AS n2_com_loco, COALESCE(MAX(r3_score_loco) FILTER (WHERE pole_stratum_slug = 'nms_n2_health_care_local'), 0.0) AS n2_hlt_loco,
        COALESCE(MAX(r3_score_loco) FILTER (WHERE pole_stratum_slug = 'nms_n2_leisure_green_culture'), 0.0) AS n2_lei_loco
    FROM tmp_pyramid_ring3_scores WHERE h3_res = 10 GROUP BY 1
),
r9_piv AS (
    SELECT cell_h3, COALESCE(MAX(r3_score_raw) FILTER (WHERE pole_stratum_slug = 'nms_n3_urban_core_hub'), 0.0) AS n3_cor_raw, COALESCE(MAX(r3_score_aff) FILTER (WHERE pole_stratum_slug = 'nms_n3_urban_core_hub'), 0.0) AS n3_cor_aff, COALESCE(MAX(r3_score_loco) FILTER (WHERE pole_stratum_slug = 'nms_n3_urban_core_hub'), 0.0) AS n3_cor_loco
    FROM tmp_pyramid_ring3_scores WHERE h3_res = 9 GROUP BY 1
)
SELECT am.h3_res12::BIGINT AS h3_res12, am.h3_res11::BIGINT AS h3_res11, am.h3_res10::BIGINT AS h3_res10, am.h3_res9::BIGINT AS h3_res9, am.h3_res8::BIGINT AS h3_res8,
    COALESCE(s11.n1_ret_raw, 0.0)::DOUBLE AS score_n1_retail_raw, COALESCE(s11.n1_ret_aff, 0.0)::DOUBLE AS score_n1_retail_aff, COALESCE(s11.n1_ret_loco, 0.0)::DOUBLE AS score_n1_retail_loco, COALESCE(s11.n1_trn_loco, 0.0)::DOUBLE AS score_n1_transit_loco,
    COALESCE(s10.n2_com_raw, 0.0)::DOUBLE AS score_n2_commercial_raw, COALESCE(s10.n2_com_aff, 0.0)::DOUBLE AS score_n2_commercial_aff, COALESCE(s10.n2_com_loco, 0.0)::DOUBLE AS score_n2_commercial_loco, COALESCE(s10.n2_hlt_loco, 0.0)::DOUBLE AS score_n2_health_loco, COALESCE(s10.n2_lei_loco, 0.0)::DOUBLE AS score_n2_leisure_loco,
    COALESCE(s9.n3_cor_raw, 0.0)::DOUBLE AS score_n3_core_raw, COALESCE(s9.n3_cor_aff, 0.0)::DOUBLE AS score_n3_core_aff, COALESCE(s9.n3_cor_loco, 0.0)::DOUBLE AS score_n3_core_loco,
    ROUND((COALESCE(s11.n1_ret_loco, 0.0) + COALESCE(s11.n1_trn_loco, 0.0)) / GREATEST(1.0, COALESCE(s10.n2_com_loco, 0.0) + COALESCE(s10.n2_hlt_loco, 0.0) + COALESCE(s10.n2_lei_loco, 0.0)), 4)::DOUBLE AS gravity_scale_ratio_n1_n2,
    ROUND((COALESCE(s10.n2_com_loco, 0.0) + COALESCE(s10.n2_hlt_loco, 0.0) + COALESCE(s10.n2_lei_loco, 0.0)) / GREATEST(1.0, COALESCE(s9.n3_cor_loco, 0.0)), 4)::DOUBLE AS gravity_scale_ratio_n2_n3
FROM tmp_pyramid_active_magnets am LEFT JOIN r11_piv s11 ON am.h3_res11 = s11.cell_h3 LEFT JOIN r10_piv s10 ON am.h3_res10 = s10.cell_h3 LEFT JOIN r9_piv s9 ON am.h3_res9 = s9.cell_h3 ORDER BY am.h3_res12 ASC;

CREATE OR REPLACE TEMP TABLE tmp_pyramid_nms_evaluated AS
WITH orig_r8 AS (
    SELECT COALESCE(NULLIF(h3_res8, 0), h3_to_parent_macro(origin_res11, 8))::BIGINT AS h3_res8, COUNT(DISTINCT origin_res11) AS n_orig_r11,
        COUNT(DISTINCT h3_to_parent_macro(origin_res11, 10)) AS n_orig_r10, COUNT(DISTINCT COALESCE(NULLIF(h3_res9, 0), h3_to_parent_macro(origin_res11, 9))) AS n_orig_r9
    FROM {origins_res11_expr} WHERE origin_res11 IS NOT NULL AND origin_res11 > 0 GROUP BY 1
),
nbr_cmp AS (
    SELECT s.pole_stratum_slug, s.cell_h3,
        COALESCE(BOOL_OR(n.r3_score_raw > s.r3_score_raw OR (n.r3_score_raw = s.r3_score_raw AND n.local_raw > s.local_raw) OR (n.r3_score_raw = s.r3_score_raw AND n.local_raw = s.local_raw AND n.cell_h3 < s.cell_h3)), FALSE) AS dom_raw,
        COALESCE(BOOL_OR(n.r3_score_aff > s.r3_score_aff OR (n.r3_score_aff = s.r3_score_aff AND n.local_aff > s.local_aff) OR (n.r3_score_aff = s.r3_score_aff AND n.local_aff = s.local_aff AND n.cell_h3 < s.cell_h3)), FALSE) AS dom_aff,
        COALESCE(BOOL_OR(n.r3_score_loco > s.r3_score_loco OR (n.r3_score_loco = s.r3_score_loco AND n.local_loco > s.local_loco) OR (n.r3_score_loco = s.r3_score_loco AND n.local_loco = s.local_loco AND n.cell_h3 < s.cell_h3)), FALSE) AS dom_loco
    FROM tmp_pyramid_ring3_scores s LEFT JOIN tmp_nms_k3_pairs k3 ON s.cell_h3 = k3.center_cell AND k3.ring_dist >= 1
    LEFT JOIN tmp_pyramid_ring3_scores n ON s.pole_stratum_slug = n.pole_stratum_slug AND k3.neighbor_cell = n.cell_h3 GROUP BY 1, 2
)
SELECT s.*, (NOT c.dom_raw AND s.r3_score_raw > 0)::BOOLEAN AS is_max_raw, (NOT c.dom_aff AND s.r3_score_aff > 0)::BOOLEAN AS is_max_aff, (NOT c.dom_loco AND s.r3_score_loco > 0)::BOOLEAN AS is_max_loco,
    (SUM(s.r3_score_raw) OVER (PARTITION BY s.pole_stratum_slug, s.h3_res8) / GREATEST(COUNT(*) OVER (PARTITION BY s.pole_stratum_slug, s.h3_res8), CASE WHEN s.h3_res = 11 THEN COALESCE(o8.n_orig_r11, 1) WHEN s.h3_res = 10 THEN COALESCE(o8.n_orig_r10, 1) ELSE COALESCE(o8.n_orig_r9, 1) END))::DOUBLE AS mean_raw_res8,
    (SUM(s.r3_score_aff) OVER (PARTITION BY s.pole_stratum_slug, s.h3_res8) / GREATEST(COUNT(*) OVER (PARTITION BY s.pole_stratum_slug, s.h3_res8), CASE WHEN s.h3_res = 11 THEN COALESCE(o8.n_orig_r11, 1) WHEN s.h3_res = 10 THEN COALESCE(o8.n_orig_r10, 1) ELSE COALESCE(o8.n_orig_r9, 1) END))::DOUBLE AS mean_aff_res8,
    (SUM(s.r3_score_loco) OVER (PARTITION BY s.pole_stratum_slug, s.h3_res8) / GREATEST(COUNT(*) OVER (PARTITION BY s.pole_stratum_slug, s.h3_res8), CASE WHEN s.h3_res = 11 THEN COALESCE(o8.n_orig_r11, 1) WHEN s.h3_res = 10 THEN COALESCE(o8.n_orig_r10, 1) ELSE COALESCE(o8.n_orig_r9, 1) END))::DOUBLE AS mean_loco_res8,
    (COALESCE(o8.n_orig_r11, 0) <= CAST(TRIM(cfg.rural_max_origins_res8) AS INTEGER) AND MAX(s.r3_score_loco) OVER (PARTITION BY s.pole_stratum_slug, s.h3_res8) < CAST(TRIM(cfg.tau_med_urban) AS DOUBLE))::BOOLEAN AS is_rural_block,
    TRIM(cfg.routing_stratum)::VARCHAR AS routing_stratum, TRIM(cfg.level_id)::VARCHAR AS level_id,
    CAST(TRIM(cfg.tau_low) AS DOUBLE) AS tau_low, CAST(TRIM(cfg.tau_med_urban) AS DOUBLE) AS tau_med_urban, CAST(TRIM(cfg.tau_high) AS DOUBLE) AS tau_high, CAST(TRIM(cfg.tau_abs_floor) AS DOUBLE) AS tau_abs_floor, CAST(TRIM(cfg.rel_res8_ratio) AS DOUBLE) AS rel_res8_ratio, CAST(TRIM(cfg.rel_res8_mean_floor) AS DOUBLE) AS rel_res8_mean_floor,
    TRIM(cfg.walk_s_m)::VARCHAR AS walk_s_m, TRIM(cfg.bike_s_m)::VARCHAR AS bike_s_m, TRIM(cfg.tc_s_m)::VARCHAR AS tc_s_m, TRIM(cfg.auto_s_m)::VARCHAR AS auto_s_m,
    CAST(TRIM(cfg.knn_quota) AS SMALLINT) AS knn_quota, CAST(TRIM(cfg.knn_safety_margin) AS SMALLINT) AS knn_safety_margin
FROM tmp_pyramid_ring3_scores s JOIN nbr_cmp c ON s.pole_stratum_slug = c.pole_stratum_slug AND s.cell_h3 = c.cell_h3
JOIN tmp_cfg_pyramid_strata_25 cfg ON s.pole_stratum_slug = TRIM(cfg.pole_stratum_slug) LEFT JOIN orig_r8 o8 ON s.h3_res8 = o8.h3_res8 WHERE LOWER(TRIM(cfg.enabled)) = 'true';

CREATE OR REPLACE TABLE {out_elected_poles_table} AS
WITH elected AS (
    SELECT *, CASE WHEN r3_score_loco >= tau_med_urban THEN 'URBAN_ABS' ELSE 'RURAL_REL_RES8' END::VARCHAR AS selection_regime,
        ST_X(ST_Transform(ST_Point(h3_cell_to_lng_udf(cell_h3), h3_cell_to_lat_udf(cell_h3)), 'OGC:CRS84', '{metric_crs}', true)) AS cx_3812,
        ST_Y(ST_Transform(ST_Point(h3_cell_to_lng_udf(cell_h3), h3_cell_to_lat_udf(cell_h3)), 'OGC:CRS84', '{metric_crs}', true)) AS cy_3812
    FROM tmp_pyramid_nms_evaluated
    WHERE is_max_loco AND r3_score_loco >= tau_abs_floor AND (r3_score_loco >= tau_med_urban OR (is_rural_block AND (r3_score_loco / GREATEST(rel_res8_mean_floor, mean_loco_res8)) >= rel_res8_ratio))
),
anchors AS (
    SELECT origin_res11, h3_res9, h3_res8, n_child_res12, is_true_intersection, x_3812, y_3812, lon, lat, 1 AS is_toi_origin
    FROM {origins_res11_expr} WHERE origin_res11 IS NOT NULL AND origin_res11 > 0
    UNION ALL
    SELECT m.h3_res11 AS origin_res11, FIRST(m.h3_res9) AS h3_res9, FIRST(m.h3_res8) AS h3_res8, COUNT(*)::INTEGER AS n_child_res12, FALSE AS is_true_intersection,
        ST_X(ST_Transform(ST_Point(h3_cell_to_lng_udf(m.h3_res11), h3_cell_to_lat_udf(m.h3_res11)), 'OGC:CRS84', '{metric_crs}', true)) AS x_3812,
        ST_Y(ST_Transform(ST_Point(h3_cell_to_lng_udf(m.h3_res11), h3_cell_to_lat_udf(m.h3_res11)), 'OGC:CRS84', '{metric_crs}', true)) AS y_3812,
        h3_cell_to_lng_udf(m.h3_res11) AS lon, h3_cell_to_lat_udf(m.h3_res11) AS lat, 0 AS is_toi_origin
    FROM tmp_pyramid_active_magnets m LEFT JOIN {origins_res11_expr} ex ON m.h3_res11 = ex.origin_res11
    WHERE m.h3_res11 > 0 AND ex.origin_res11 IS NULL GROUP BY 1
)
SELECT (e.pole_stratum_slug || '__' || printf('%015x', e.cell_h3))::VARCHAR AS pole_id,
    e.pole_stratum_slug::VARCHAR AS pole_stratum_slug, e.routing_stratum::VARCHAR AS routing_stratum, e.level_id::VARCHAR AS level_id,
    e.cell_h3::BIGINT AS elected_cell_h3, e.h3_res::SMALLINT AS elected_h3_res, e.selection_regime::VARCHAR AS selection_regime,
    e.r3_score_raw::DOUBLE AS r3_score_raw, e.r3_score_aff::DOUBLE AS r3_score_aff, e.r3_score_loco::DOUBLE AS r3_score_loco,
    e.entity_count_in_ring3::INTEGER AS entity_count_in_ring3, COALESCE(o.origin_res11, 0)::BIGINT AS target_res11,
    COALESCE(NULLIF(o.h3_res9, 0), CASE WHEN o.origin_res11 > 0 THEN h3_to_parent_macro(o.origin_res11, 9) ELSE 0 END)::BIGINT AS target_res9,
    COALESCE(NULLIF(o.h3_res8, 0), CASE WHEN o.origin_res11 > 0 THEN h3_to_parent_macro(o.origin_res11, 8) ELSE 0 END)::BIGINT AS target_res8,
    ROUND(COALESCE(SQRT((e.cx_3812 - o.x_3812)*(e.cx_3812 - o.x_3812) + (e.cy_3812 - o.y_3812)*(e.cy_3812 - o.y_3812)), 0.0), 2)::DOUBLE AS d_tgt_offset_m,
    COALESCE(o.x_3812, e.cx_3812)::DOUBLE AS x_3812, COALESCE(o.y_3812, e.cy_3812)::DOUBLE AS y_3812,
    COALESCE(o.lon, h3_cell_to_lng_udf(e.cell_h3))::DOUBLE AS lon, COALESCE(o.lat, h3_cell_to_lat_udf(e.cell_h3))::DOUBLE AS lat,
    e.walk_s_m::VARCHAR AS walk_s_m, e.bike_s_m::VARCHAR AS bike_s_m, e.tc_s_m::VARCHAR AS tc_s_m, e.auto_s_m::VARCHAR AS auto_s_m,
    e.knn_quota::SMALLINT AS knn_quota, e.knn_safety_margin::SMALLINT AS knn_safety_margin
FROM elected e LEFT JOIN anchors o ON h3_to_parent_macro(o.origin_res11, 7) = h3_to_parent_macro(e.cell_h3, 7)
QUALIFY row_number() OVER (PARTITION BY e.pole_stratum_slug, e.cell_h3 ORDER BY COALESCE(o.is_toi_origin, 0) DESC,
    (CASE WHEN e.h3_res = 11 THEN o.origin_res11 WHEN e.h3_res = 10 THEN h3_to_parent_macro(o.origin_res11, 10) ELSE h3_to_parent_macro(o.origin_res11, 9) END = e.cell_h3) DESC,
    CASE WHEN (CASE WHEN e.h3_res = 11 THEN o.origin_res11 WHEN e.h3_res = 10 THEN h3_to_parent_macro(o.origin_res11, 10) ELSE h3_to_parent_macro(o.origin_res11, 9) END = e.cell_h3) THEN COALESCE(o.n_child_res12, 1) ELSE 0 END DESC,
    CASE WHEN (CASE WHEN e.h3_res = 11 THEN o.origin_res11 WHEN e.h3_res = 10 THEN h3_to_parent_macro(o.origin_res11, 10) ELSE h3_to_parent_macro(o.origin_res11, 9) END = e.cell_h3) THEN COALESCE(o.is_true_intersection, FALSE) ELSE FALSE END DESC,
    d_tgt_offset_m ASC, o.origin_res11 ASC) = 1
ORDER BY target_res11 ASC, pole_stratum_slug ASC, pole_id ASC;
