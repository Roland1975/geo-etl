-- core/sql/prep_targets_2d_multi_street/02_multi_street_tiers.sql
-- VERSION ID: 01
-- [REG-VAL-05], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Multi-street (n_adjacent_streets > 1) 3 entry strategies & sn_perim_tiers (R1/R2@Res11, R3@Res10).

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
    COALESCE(pc.has_path_crossing, FALSE)::BOOLEAN AS has_path_crossing,
    (COALESCE(bd.has_true_bosa_door, FALSE) OR COALESCE(tn.has_terminal_node, FALSE))::BOOLEAN AS is_terminal_cell
FROM tmp_2d_master_polys p
JOIN poly_stats ps ON p.entity_id = ps.entity_id
JOIN tmp_poly_raw_r11_links l ON p.entity_id = l.entity_id
LEFT JOIN tmp_poly_bosa_doors bd ON l.entity_id = bd.entity_id AND l.h3_res11 = bd.h3_res11
LEFT JOIN tmp_poly_path_crossings pc ON l.entity_id = pc.entity_id AND l.h3_res11 = pc.h3_res11
LEFT JOIN tmp_2d_terminal_r11 tn ON l.h3_res11 = tn.h3_res11
WHERE ps.n_adjacent_streets > 1;

CREATE OR REPLACE TABLE {out_targets_2d_table} AS
WITH poly_flags AS (
    SELECT entity_id,
        BOOL_OR(has_path_crossing) AS any_cross,
        BOOL_OR(has_true_bosa_door OR has_path_crossing) AS any_addr_or_cross,
        BOOL_OR(is_terminal_cell) AS any_term,
        row_number() OVER (PARTITION BY entity_id, street_key ORDER BY dist_to_bnd_m ASC, h3_res11 ASC) AS st_fac_rk,
        h3_res11
    FROM tmp_poly_qualified_candidates
    GROUP BY entity_id, street_key, dist_to_bnd_m, h3_res11
),
strat_filtered AS (
    SELECT c.*,
        row_number() OVER (
            PARTITION BY c.entity_id, c.street_key
            ORDER BY c.has_true_bosa_door DESC, c.has_path_crossing DESC, c.dist_to_bnd_m ASC, c.h3_res11 ASC
        ) AS st_rk
    FROM tmp_poly_qualified_candidates c
    JOIN poly_flags f ON c.entity_id = f.entity_id AND c.h3_res11 = f.h3_res11
    WHERE (c.entry_strategy = 'PATH_CROSSING_OR_FACADE' AND (c.has_path_crossing OR NOT f.any_cross))
       OR (c.entry_strategy = 'ADDR_OR_FACADE' AND (c.has_true_bosa_door OR c.has_path_crossing OR (NOT f.any_addr_or_cross AND f.st_fac_rk = 1)))
       OR (c.entry_strategy = 'TERMINAL_BLD_ONLY' AND c.is_terminal_cell)
),
r1_selected AS (
    SELECT entity_id, entity_role, primary_cat, secondary_cat, tuple_slug, label, entry_strategy,
        'R1_1_AT_RES11'::VARCHAR AS tier_rule, n_adjacent_streets, raw_r11_cnt, area_m2,
        has_true_bosa_door, has_path_crossing,
        h3_res11::BIGINT AS target_node_id, 11::SMALLINT AS target_h3_res, h3_res11::BIGINT AS anchor_res11,
        h3_res9 AS target_res9, h3_res8 AS target_res8, dist_to_bnd_m AS d_tgt_offset_m,
        x_3812, y_3812, lon, lat, walk_s_m, bike_s_m, tc_s_m, auto_s_m
    FROM strat_filtered
    WHERE raw_r11_cnt BETWEEN 1 AND 3 AND area_m2 < area_overflow_m2
    QUALIFY row_number() OVER (
        PARTITION BY entity_id
        ORDER BY has_true_bosa_door DESC, has_path_crossing DESC, dist_to_bnd_m ASC, h3_res11 ASC
    ) = 1
),
r2_selected AS (
    SELECT entity_id, entity_role, primary_cat, secondary_cat, tuple_slug, label, entry_strategy,
        'R2_3_AT_RES11'::VARCHAR AS tier_rule, n_adjacent_streets, raw_r11_cnt, area_m2,
        has_true_bosa_door, has_path_crossing,
        h3_res11::BIGINT AS target_node_id, 11::SMALLINT AS target_h3_res, h3_res11::BIGINT AS anchor_res11,
        h3_res9 AS target_res9, h3_res8 AS target_res8, dist_to_bnd_m AS d_tgt_offset_m,
        x_3812, y_3812, lon, lat, walk_s_m, bike_s_m, tc_s_m, auto_s_m
    FROM strat_filtered
    WHERE raw_r11_cnt BETWEEN 4 AND 10 AND area_m2 < area_overflow_m2
    QUALIFY row_number() OVER (
        PARTITION BY entity_id
        ORDER BY st_rk ASC, has_true_bosa_door DESC, has_path_crossing DESC, dist_to_bnd_m ASC, h3_res11 ASC
    ) <= 3
),
r3_selected AS (
    SELECT entity_id, entity_role, primary_cat, secondary_cat, tuple_slug, label, entry_strategy,
        'R3_ALL_AT_RES10'::VARCHAR AS tier_rule, n_adjacent_streets, raw_r11_cnt, area_m2,
        has_true_bosa_door, has_path_crossing,
        h3_to_parent_macro(h3_res11, 10)::BIGINT AS target_node_id,
        overflow_target_res::SMALLINT AS target_h3_res,
        h3_res11::BIGINT AS anchor_res11,
        h3_res9 AS target_res9, h3_res8 AS target_res8, dist_to_bnd_m AS d_tgt_offset_m,
        x_3812, y_3812, lon, lat, walk_s_m, bike_s_m, tc_s_m, auto_s_m
    FROM strat_filtered
    WHERE raw_r11_cnt >= 11 OR area_m2 >= area_overflow_m2
    QUALIFY row_number() OVER (
        PARTITION BY entity_id, h3_to_parent_macro(h3_res11, 10)
        ORDER BY has_true_bosa_door DESC, has_path_crossing DESC, dist_to_bnd_m ASC, h3_res11 ASC
    ) = 1
),
combined AS (
    SELECT * FROM r1_selected
    UNION ALL SELECT * FROM r2_selected
    UNION ALL SELECT * FROM r3_selected
)
SELECT * FROM combined ORDER BY target_node_id ASC, tuple_slug ASC, entity_id ASC;
