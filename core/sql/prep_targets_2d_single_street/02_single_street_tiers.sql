-- core/sql/prep_targets_2d_single_street/02_single_street_tiers.sql
-- VERSION ID: 01
-- [REG-VAL-05], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Single-street (n_adjacent_streets == 1) s1_facade_tiers (R1/R2@Res11, R3@Res10).

CREATE OR REPLACE TEMP TABLE tmp_poly_qualified_candidates AS
WITH poly_stats AS (
    SELECT entity_id,
        COUNT(DISTINCT street_key)::SMALLINT AS n_adjacent_streets,
        COUNT(DISTINCT h3_res11)::SMALLINT AS raw_r11_cnt
    FROM tmp_poly_raw_r11_links
    GROUP BY 1
)
SELECT p.entity_id, p.entity_role, p.primary_cat, p.secondary_cat, p.tuple_slug, p.label,
    p.entry_strategy, p.area_overflow_m2, p.overflow_target_res,
    p.walk_s_m, p.bike_s_m, p.tc_s_m, p.auto_s_m, p.area_m2,
    ps.n_adjacent_streets, ps.raw_r11_cnt,
    l.h3_res11, l.street_key, l.h3_res9, l.h3_res8, l.dist_to_bnd_m,
    l.x_3812, l.y_3812, l.lon, l.lat,
    COALESCE(bd.has_true_bosa_door, FALSE)::BOOLEAN AS has_true_bosa_door,
    COALESCE(pc.has_path_crossing, FALSE)::BOOLEAN AS has_path_crossing
FROM tmp_2d_master_polys p
JOIN poly_stats ps ON p.entity_id = ps.entity_id
JOIN tmp_poly_raw_r11_links l ON p.entity_id = l.entity_id
LEFT JOIN tmp_poly_bosa_doors bd ON l.entity_id = bd.entity_id AND l.h3_res11 = bd.h3_res11
LEFT JOIN tmp_poly_path_crossings pc ON l.entity_id = pc.entity_id AND l.h3_res11 = pc.h3_res11;

CREATE OR REPLACE TABLE {out_targets_2d_table} AS
WITH s1_cands AS (
    SELECT * FROM tmp_poly_qualified_candidates
    WHERE n_adjacent_streets = 1
),
r1_selected AS (
    SELECT entity_id, entity_role, primary_cat, secondary_cat, tuple_slug, label, entry_strategy,
        'R1_1_AT_RES11'::VARCHAR AS tier_rule, n_adjacent_streets, raw_r11_cnt, area_m2,
        has_true_bosa_door, has_path_crossing,
        h3_res11::BIGINT AS target_node_id, 11::SMALLINT AS target_h3_res, h3_res11::BIGINT AS anchor_res11,
        h3_res9 AS target_res9, h3_res8 AS target_res8, dist_to_bnd_m AS d_tgt_offset_m,
        x_3812, y_3812, lon, lat, walk_s_m, bike_s_m, tc_s_m, auto_s_m
    FROM s1_cands
    WHERE raw_r11_cnt BETWEEN 1 AND 3 AND area_m2 < area_overflow_m2
    QUALIFY row_number() OVER (
        PARTITION BY entity_id
        ORDER BY has_true_bosa_door DESC, has_path_crossing DESC, dist_to_bnd_m ASC, h3_res11 ASC
    ) = 1
),
r2_ranked AS (
    SELECT *,
        row_number() OVER (
            PARTITION BY entity_id
            ORDER BY has_true_bosa_door DESC, (x_3812 + y_3812) ASC, dist_to_bnd_m ASC, h3_res11 ASC
        ) AS rk_start,
        row_number() OVER (
            PARTITION BY entity_id
            ORDER BY has_true_bosa_door DESC, (x_3812 + y_3812) DESC, dist_to_bnd_m ASC, h3_res11 DESC
        ) AS rk_end
    FROM s1_cands
    WHERE raw_r11_cnt BETWEEN 4 AND 10 AND area_m2 < area_overflow_m2
),
r2_selected AS (
    SELECT entity_id, entity_role, primary_cat, secondary_cat, tuple_slug, label, entry_strategy,
        'R2_2_AT_RES11'::VARCHAR AS tier_rule, n_adjacent_streets, raw_r11_cnt, area_m2,
        has_true_bosa_door, has_path_crossing,
        h3_res11::BIGINT AS target_node_id, 11::SMALLINT AS target_h3_res, h3_res11::BIGINT AS anchor_res11,
        h3_res9 AS target_res9, h3_res8 AS target_res8, dist_to_bnd_m AS d_tgt_offset_m,
        x_3812, y_3812, lon, lat, walk_s_m, bike_s_m, tc_s_m, auto_s_m
    FROM r2_ranked
    WHERE rk_start = 1 OR rk_end = 1
    QUALIFY row_number() OVER (
        PARTITION BY entity_id
        ORDER BY LEAST(rk_start, rk_end) ASC, has_true_bosa_door DESC, dist_to_bnd_m ASC, h3_res11 ASC
    ) <= 2
),
r3_r10_anchors AS (
    SELECT *,
        h3_to_parent_macro(h3_res11, 10)::BIGINT AS node_r10
    FROM s1_cands
    WHERE raw_r11_cnt >= 11 OR area_m2 >= area_overflow_m2
    QUALIFY row_number() OVER (
        PARTITION BY entity_id, h3_to_parent_macro(h3_res11, 10)
        ORDER BY has_true_bosa_door DESC, has_path_crossing DESC, dist_to_bnd_m ASC, h3_res11 ASC
    ) = 1
),
r3_selected AS (
    SELECT entity_id, entity_role, primary_cat, secondary_cat, tuple_slug, label, entry_strategy,
        'R3_2_AT_RES10'::VARCHAR AS tier_rule, n_adjacent_streets, raw_r11_cnt, area_m2,
        has_true_bosa_door, has_path_crossing,
        node_r10::BIGINT AS target_node_id, overflow_target_res::SMALLINT AS target_h3_res, h3_res11::BIGINT AS anchor_res11,
        h3_res9 AS target_res9, h3_res8 AS target_res8, dist_to_bnd_m AS d_tgt_offset_m,
        x_3812, y_3812, lon, lat, walk_s_m, bike_s_m, tc_s_m, auto_s_m
    FROM r3_r10_anchors
    QUALIFY row_number() OVER (
        PARTITION BY entity_id
        ORDER BY has_true_bosa_door DESC, has_path_crossing DESC, dist_to_bnd_m ASC, node_r10 ASC
    ) <= 2
),
combined AS (
    SELECT * FROM r1_selected
    UNION ALL SELECT * FROM r2_selected
    UNION ALL SELECT * FROM r3_selected
)
SELECT * FROM combined ORDER BY target_node_id ASC, tuple_slug ASC, entity_id ASC;
