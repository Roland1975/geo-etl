-- core/sql/compute_tt_matrix_res12/04_block_batches.sql
-- [REG-VAL-05], [REG-VAL-08], [GLOBAL-ARC-25] & [GLOBAL-ARC-45] Diagnostic SQL probes (PROBE_TT_ORDER_VIOLATION & PROBE_BARRIER_ENCLAVE_TOP5).

CREATE OR REPLACE TEMP TABLE tmp_tt_order_violations AS
SELECT
    COUNT(*)::BIGINT AS total_magnets,
    COUNT(*) FILTER (
        WHERE ((tt1_park_walk_s IS NOT NULL AND tt2_park_walk_s IS NOT NULL AND tt1_park_walk_s > tt2_park_walk_s) OR (tt1_park_walk_s IS NULL AND tt2_park_walk_s IS NOT NULL))
           OR COALESCE(delta_tt3_tt1_park_walk_s, 0) < 0
           OR ((tt1_supermarket_walk_s IS NOT NULL AND tt2_supermarket_walk_s IS NOT NULL AND tt1_supermarket_walk_s > tt2_supermarket_walk_s) OR (tt1_supermarket_walk_s IS NULL AND tt2_supermarket_walk_s IS NOT NULL))
           OR ((tt1_pharmacy_walk_s IS NOT NULL AND tt2_pharmacy_walk_s IS NOT NULL AND tt1_pharmacy_walk_s > tt2_pharmacy_walk_s) OR (tt1_pharmacy_walk_s IS NULL AND tt2_pharmacy_walk_s IS NOT NULL))
           OR COALESCE(delta_tt3_tt1_pharmacy_walk_s, 0) < 0
           OR ((tt1_edu_primary_walk_s IS NOT NULL AND tt2_edu_primary_walk_s IS NOT NULL AND tt1_edu_primary_walk_s > tt2_edu_primary_walk_s) OR (tt1_edu_primary_walk_s IS NULL AND tt2_edu_primary_walk_s IS NOT NULL))
           OR ((tt1_sncb_rail_auto_s IS NOT NULL AND tt2_sncb_rail_auto_s IS NOT NULL AND tt1_sncb_rail_auto_s > tt2_sncb_rail_auto_s) OR (tt1_sncb_rail_auto_s IS NULL AND tt2_sncb_rail_auto_s IS NOT NULL))
           OR ((tt1_hospital_auto_s IS NOT NULL AND tt2_hospital_auto_s IS NOT NULL AND tt1_hospital_auto_s > tt2_hospital_auto_s) OR (tt1_hospital_auto_s IS NULL AND tt2_hospital_auto_s IS NOT NULL))
           OR COALESCE(disp_ratio_hospital_auto, 1.0) < 1.0
           OR COALESCE(disp_ratio_sncb_auto, 1.0) < 1.0
           OR COALESCE(disp_ratio_supermarket_walk, 1.0) < 1.0
           OR COALESCE(disp_ratio_edu_primary_walk, 1.0) < 1.0
           OR COALESCE(barrier_ratio_park_walk, 1.0) < 1.0
           OR COALESCE(barrier_ratio_campus_walk, 1.0) < 1.0
           OR COALESCE(barrier_ratio_n1_retail_walk, 1.0) < 1.0
           OR COALESCE(barrier_ratio_n2_quarter_walk, 1.0) < 1.0
           OR (tt1_park_transit_s IS NOT NULL AND tt1_park_walk_s IS NOT NULL AND tt1_park_transit_s > tt1_park_walk_s)
           OR COALESCE(tt1_park_walk_s, 0) < 0 OR COALESCE(tt2_park_walk_s, 0) < 0 OR COALESCE(tt1_park_transit_s, 0) < 0
           OR COALESCE(tt1_supermarket_walk_s, 0) < 0 OR COALESCE(tt2_supermarket_walk_s, 0) < 0
           OR COALESCE(tt1_pharmacy_walk_s, 0) < 0 OR COALESCE(tt2_pharmacy_walk_s, 0) < 0
           OR COALESCE(tt1_edu_primary_walk_s, 0) < 0 OR COALESCE(tt2_edu_primary_walk_s, 0) < 0
           OR COALESCE(tt1_sncb_rail_auto_s, 0) < 0 OR COALESCE(tt2_sncb_rail_auto_s, 0) < 0
           OR COALESCE(tt1_hospital_auto_s, 0) < 0 OR COALESCE(tt2_hospital_auto_s, 0) < 0
    )::BIGINT AS order_violation_cnt
FROM {output_table_name};

CREATE OR REPLACE TEMP TABLE tmp_tt_barrier_enclave_top5 AS
SELECT
    t.h3_res12::BIGINT AS h3_res12,
    COALESCE(t.street_fr, 'UNKNOWN')::VARCHAR AS street_fr,
    COALESCE(p.nearest_park_label, 'lu_park__park')::VARCHAR AS nearest_park_label,
    ROUND(COALESCE(m.dist_park_perim_m, 0.0), 1)::DOUBLE AS dist_park_perim_m,
    COALESCE(p.d1_park_walk_m, CAST(ROUND(COALESCE(m.dist_park_perim_m, 0.0)) AS INTEGER))::INTEGER AS d1_park_walk_m,
    COALESCE(t.tt1_park_walk_s, 0)::SMALLINT AS tt1_park_walk_s,
    ROUND(COALESCE(t.barrier_ratio_park_walk, 1.0), 2)::DOUBLE AS barrier_ratio_park_walk,
    ROUND(COALESCE(t.barrier_ratio_campus_walk, 1.0), 2)::DOUBLE AS barrier_ratio_campus_walk,
    ROUND(COALESCE(t.barrier_ratio_n1_retail_walk, 1.0), 2)::DOUBLE AS barrier_ratio_n1_retail_walk,
    ROUND(COALESCE(t.barrier_ratio_n2_quarter_walk, 1.0), 2)::DOUBLE AS barrier_ratio_n2_quarter_walk
FROM {output_table_name} t
LEFT JOIN tmp_tt_road_magnets m ON t.h3_res12 = m.h3_res12
LEFT JOIN tmp_tt_pivot_aux p ON t.h3_res12 = p.h3_res12
ORDER BY
    CASE
        WHEN COALESCE(m.dist_park_perim_m, 9999.0) <= {enclave_perim_max_m}
         AND COALESCE(t.tt1_park_walk_s, 0) >= {enclave_tt_min_s}
        THEN 0
        ELSE 1
    END ASC,
    t.barrier_ratio_park_walk DESC,
    COALESCE(t.tt1_park_walk_s, 0) DESC,
    t.h3_res12 ASC
LIMIT 5;
