-- core/sql/probe_regional_macro_routes/02_finalize_macro_edges.sql
-- VERSION ID: 01
-- [REG-VAL-05], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Materializes macro_edges_res9 and transit_hub_probes_res9 sorted by parent_res9.

CREATE OR REPLACE TABLE {out_macro_edges_table} AS
WITH d0_pairs AS (
    SELECT p.parent_res9, p.origin_res11, t.target_res11, 'pedestrian'::VARCHAR AS mode,
        0::SMALLINT AS travel_time_sec, 0::INTEGER AS network_dist_m
    FROM tmp_macro_sampled_parents p JOIN tmp_macro_unique_targets t ON p.origin_res11 = t.target_res11
    WHERE t.elig_walk
    UNION ALL
    SELECT p.parent_res9, p.origin_res11, t.target_res11, 'bicycle'::VARCHAR AS mode,
        0::SMALLINT AS travel_time_sec, 0::INTEGER AS network_dist_m
    FROM tmp_macro_sampled_parents p JOIN tmp_macro_unique_targets t ON p.origin_res11 = t.target_res11
    WHERE t.elig_bike
    UNION ALL
    SELECT p.parent_res9, p.origin_res11, t.target_res11, 'auto'::VARCHAR AS mode,
        0::SMALLINT AS travel_time_sec, 0::INTEGER AS network_dist_m
    FROM tmp_macro_sampled_parents p JOIN tmp_macro_unique_targets t ON p.origin_res11 = t.target_res11
    WHERE t.elig_auto
),
raw_pairs AS (
    SELECT parent_res9, origin_res11, target_res11, mode, travel_time_sec, network_dist_m
    FROM d0_pairs
    UNION ALL
    SELECT
        p.parent_res9,
        p.origin_res11,
        r.target_res11::BIGINT AS target_res11,
        r.mode::VARCHAR AS mode,
        LEAST(32000, GREATEST(0, r.travel_time_sec))::SMALLINT AS travel_time_sec,
        GREATEST(0, r.network_dist_m)::INTEGER AS network_dist_m
    FROM v_macro_valhalla_raw r
    JOIN tmp_macro_sampled_parents p ON r.parent_res9 = p.parent_res9
    WHERE p.origin_res11 != r.target_res11
),
dedup_anchor AS (
    SELECT
        parent_res9,
        origin_res11,
        target_res11,
        mode,
        MIN(travel_time_sec)::SMALLINT AS travel_time_sec,
        MIN(network_dist_m)::INTEGER AS network_dist_m
    FROM raw_pairs
    GROUP BY 1, 2, 3, 4
)
SELECT
    a.parent_res9::BIGINT AS parent_res9,
    a.origin_res11::BIGINT AS origin_res11,
    a.target_res11::BIGINT AS target_res11,
    e.macro_cat::VARCHAR AS macro_cat,
    e.tuple_slug::VARCHAR AS tuple_slug,
    e.entity_id::VARCHAR AS entity_id,
    a.mode::VARCHAR AS mode,
    a.travel_time_sec::SMALLINT AS travel_time_sec,
    a.network_dist_m::INTEGER AS network_dist_m
FROM dedup_anchor a
JOIN tmp_macro_entity_targets e ON a.target_res11 = e.target_res11
WHERE (a.mode = 'pedestrian' AND e.elig_walk)
   OR (a.mode = 'bicycle' AND e.elig_bike)
   OR (a.mode = 'auto' AND e.elig_auto)
ORDER BY a.parent_res9 ASC, a.target_res11 ASC, a.mode ASC, e.entity_id ASC;

CREATE OR REPLACE TABLE {out_probes_table} AS
SELECT
    p.parent_res9::BIGINT AS parent_res9,
    p.origin_res11::BIGINT AS origin_res11,
    COALESCE(tc.tt_transit_hub_s, 900)::SMALLINT AS tt_transit_hub_s,
    COALESCE(tc.tt_auto_hub_s, 900)::SMALLINT AS tt_auto_hub_s,
    ROUND(COALESCE(tc.tc_vs_car_ratio, 1.0), 2)::DOUBLE AS tc_vs_car_ratio
FROM tmp_macro_sampled_parents p
LEFT JOIN v_macro_tc_probes tc ON p.parent_res9 = tc.parent_res9
ORDER BY p.parent_res9 ASC;
