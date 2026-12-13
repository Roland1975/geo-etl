-- core/sql/exp_build_rollups_and_gis/01_rollup_res9_res8.sql
-- [REG-EXP-02] [GLOBAL-ARC-10] [GLOBAL-ARC-20] [GLOBAL-ARC-45] [GLOBAL-ARC-49] [GLOBAL-ARC-50] [GLOBAL-ARC-51]
-- Single-pass H3 res12 canonical packs join and QA-filtered H3 res9/res8 BI rollups (30 scalar columns each).

CREATE OR REPLACE TEMP TABLE tmp_exp_r12_joined AS
SELECT
    s.h3_res12, s.h3_res9, s.h3_res8, s.country_iso2, s.is_xborder_local, s.is_xborder_rail_hub, s.data_confidence_score, s.qa_status_code,
    l.n_buildings, l.n_addresses, l.n_bosa_units, l.built_coverage_2d, l.floor_area_ratio_3d, l.calm_street_ratio, l.true_canopy_ratio, l.dist_park_perim_m,
    m.local_poi_cnt, m.brand_affluence_score, p.gravity_n3_urban_core_score, p.tt1_n3_urban_core_transit_s, p.tt1_n3_urban_core_auto_s,
    g.local_transit_stop_cnt, g.tt1_rail_station_walk_s, g.tt1_rail_station_transit_s
FROM {pack_spine_expr} s
LEFT JOIN {pack_local_expr} l USING (h3_res12)
LEFT JOIN {pack_magnets_expr} m USING (h3_res12)
LEFT JOIN {pack_poles_expr} p USING (h3_res12)
LEFT JOIN {pack_gtfs_expr} g USING (h3_res12);

CREATE OR REPLACE TEMP TABLE {out_rollup_res9} AS
WITH base AS (
    SELECT
        j.h3_res9::BIGINT AS h3_res9, COUNT(*)::BIGINT AS total_cnt,
        COUNT(*) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER'))::INTEGER AS active_cells_res12_cnt,
        COUNT(*) FILTER (WHERE j.qa_status_code LIKE 'QA_ROUTING_ORPHAN_%' OR j.qa_status_code = 'QA_MISSING_ADMIN')::INTEGER AS excluded_orphan_cells_cnt,
        COUNT(*) FILTER (WHERE j.qa_status_code = 'ENCLAVE_BARRIER')::INTEGER AS enclave_barrier_cells_cnt,
        COALESCE(SUM(j.n_buildings) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')), 0)::INTEGER AS n_buildings_sum, COALESCE(SUM(j.n_addresses) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')), 0)::INTEGER AS n_addresses_sum,
        COALESCE(SUM(j.n_bosa_units) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')), 0)::INTEGER AS n_bosa_units_sum, COALESCE(SUM(j.local_poi_cnt) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')), 0)::INTEGER AS local_poi_cnt_sum,
        COALESCE(SUM(j.local_transit_stop_cnt) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')), 0)::INTEGER AS local_transit_stop_cnt_sum,
        CAST(AVG(j.data_confidence_score) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) AS FLOAT) AS data_confidence_score_avg, CAST(AVG(j.built_coverage_2d) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) AS FLOAT) AS built_coverage_2d_avg,
        CAST(AVG(j.floor_area_ratio_3d) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) AS FLOAT) AS floor_area_ratio_3d_avg, CAST(AVG(j.calm_street_ratio) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) AS FLOAT) AS calm_street_ratio_avg,
        CAST(AVG(j.true_canopy_ratio) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) AS FLOAT) AS true_canopy_ratio_avg, CAST(AVG(j.brand_affluence_score) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) AS FLOAT) AS brand_affluence_score_avg,
        CAST(AVG(j.gravity_n3_urban_core_score) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) AS FLOAT) AS gravity_n3_urban_core_score_avg,
        CAST(ROUND(MEDIAN(j.tt1_rail_station_walk_s) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER'))) AS INTEGER) AS tt1_rail_station_walk_s_med, CAST(ROUND(MEDIAN(j.tt1_rail_station_transit_s) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER'))) AS INTEGER) AS tt1_rail_station_transit_s_med,
        CAST(ROUND(MEDIAN(j.tt1_n3_urban_core_transit_s) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER'))) AS INTEGER) AS tt1_n3_urban_core_transit_s_med, CAST(ROUND(MEDIAN(j.tt1_n3_urban_core_auto_s) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER'))) AS INTEGER) AS tt1_n3_urban_core_auto_s_med,
        CAST(ROUND(MEDIAN(j.dist_park_perim_m) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER'))) AS INTEGER) AS dist_park_perim_m_med,
        CAST(100.0 * AVG(CASE WHEN COALESCE(j.is_xborder_local, FALSE) THEN 1.0 ELSE 0.0 END) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) AS FLOAT) AS xborder_local_share_pct,
        CAST(100.0 * AVG(CASE WHEN COALESCE(j.is_xborder_rail_hub, FALSE) THEN 1.0 ELSE 0.0 END) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) AS FLOAT) AS xborder_rail_hub_share_pct
    FROM tmp_exp_r12_joined j GROUP BY j.h3_res9 HAVING COUNT(*) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) > 0
),
dom AS (
    SELECT h3_res9::BIGINT AS h3_res9, country_iso2::VARCHAR AS country_iso2_dominant FROM (
        SELECT h3_res9, country_iso2, ROW_NUMBER() OVER (PARTITION BY h3_res9 ORDER BY COUNT(*) DESC, country_iso2 ASC) AS rn
        FROM tmp_exp_r12_joined WHERE qa_status_code IN ('OK', 'ENCLAVE_BARRIER') GROUP BY h3_res9, country_iso2
    ) WHERE rn = 1
),
cov AS (
    SELECT b.*, d.country_iso2_dominant, (COALESCE(ref.corridor_countries_cnt, 1) >= 2)::BOOLEAN AS is_border_hex,
           CAST(LEAST(1.0, GREATEST(0.0, b.active_cells_res12_cnt::DOUBLE / GREATEST(COALESCE(ref.corridor_cells_cnt, b.total_cnt), 1)::DOUBLE)) AS FLOAT) AS cell_coverage_ratio
    FROM base b JOIN dom d ON b.h3_res9 = d.h3_res9 LEFT JOIN tmp_exp_corridor_ref_r9 ref ON b.h3_res9 = ref.h3_res9
)
SELECT
    c.h3_res9, LOWER(printf('%x', c.h3_res9))::VARCHAR AS h3_res9_hex, CAST(h3_cell_to_lat_udf(c.h3_res9) AS FLOAT) AS lat, CAST(h3_cell_to_lng_udf(c.h3_res9) AS FLOAT) AS lon,
    c.country_iso2_dominant, c.is_border_hex, c.active_cells_res12_cnt, c.excluded_orphan_cells_cnt, c.enclave_barrier_cells_cnt, c.cell_coverage_ratio,
    (c.cell_coverage_ratio < 1.0 AND (c.is_border_hex OR c.cell_coverage_ratio < {partial_border_threshold}))::BOOLEAN AS is_partial_border_hex,
    c.n_buildings_sum, c.n_addresses_sum, c.n_bosa_units_sum, c.local_poi_cnt_sum, c.local_transit_stop_cnt_sum,
    c.data_confidence_score_avg, c.built_coverage_2d_avg, c.floor_area_ratio_3d_avg, c.calm_street_ratio_avg, c.true_canopy_ratio_avg, c.brand_affluence_score_avg, c.gravity_n3_urban_core_score_avg,
    c.tt1_rail_station_walk_s_med, c.tt1_rail_station_transit_s_med, c.tt1_n3_urban_core_transit_s_med, c.tt1_n3_urban_core_auto_s_med, c.dist_park_perim_m_med,
    c.xborder_local_share_pct, c.xborder_rail_hub_share_pct
FROM cov c ORDER BY c.h3_res9 ASC;

CREATE OR REPLACE TEMP TABLE {out_rollup_res8} AS
WITH base AS (
    SELECT
        j.h3_res8::BIGINT AS h3_res8, COUNT(*)::BIGINT AS total_cnt,
        COUNT(*) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER'))::INTEGER AS active_cells_res12_cnt,
        COUNT(*) FILTER (WHERE j.qa_status_code LIKE 'QA_ROUTING_ORPHAN_%' OR j.qa_status_code = 'QA_MISSING_ADMIN')::INTEGER AS excluded_orphan_cells_cnt,
        COUNT(*) FILTER (WHERE j.qa_status_code = 'ENCLAVE_BARRIER')::INTEGER AS enclave_barrier_cells_cnt,
        COALESCE(SUM(j.n_buildings) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')), 0)::INTEGER AS n_buildings_sum, COALESCE(SUM(j.n_addresses) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')), 0)::INTEGER AS n_addresses_sum,
        COALESCE(SUM(j.n_bosa_units) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')), 0)::INTEGER AS n_bosa_units_sum, COALESCE(SUM(j.local_poi_cnt) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')), 0)::INTEGER AS local_poi_cnt_sum,
        COALESCE(SUM(j.local_transit_stop_cnt) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')), 0)::INTEGER AS local_transit_stop_cnt_sum,
        CAST(AVG(j.data_confidence_score) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) AS FLOAT) AS data_confidence_score_avg, CAST(AVG(j.built_coverage_2d) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) AS FLOAT) AS built_coverage_2d_avg,
        CAST(AVG(j.floor_area_ratio_3d) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) AS FLOAT) AS floor_area_ratio_3d_avg, CAST(AVG(j.calm_street_ratio) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) AS FLOAT) AS calm_street_ratio_avg,
        CAST(AVG(j.true_canopy_ratio) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) AS FLOAT) AS true_canopy_ratio_avg, CAST(AVG(j.brand_affluence_score) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) AS FLOAT) AS brand_affluence_score_avg,
        CAST(AVG(j.gravity_n3_urban_core_score) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) AS FLOAT) AS gravity_n3_urban_core_score_avg,
        CAST(ROUND(MEDIAN(j.tt1_rail_station_walk_s) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER'))) AS INTEGER) AS tt1_rail_station_walk_s_med, CAST(ROUND(MEDIAN(j.tt1_rail_station_transit_s) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER'))) AS INTEGER) AS tt1_rail_station_transit_s_med,
        CAST(ROUND(MEDIAN(j.tt1_n3_urban_core_transit_s) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER'))) AS INTEGER) AS tt1_n3_urban_core_transit_s_med, CAST(ROUND(MEDIAN(j.tt1_n3_urban_core_auto_s) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER'))) AS INTEGER) AS tt1_n3_urban_core_auto_s_med,
        CAST(ROUND(MEDIAN(j.dist_park_perim_m) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER'))) AS INTEGER) AS dist_park_perim_m_med,
        CAST(100.0 * AVG(CASE WHEN COALESCE(j.is_xborder_local, FALSE) THEN 1.0 ELSE 0.0 END) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) AS FLOAT) AS xborder_local_share_pct,
        CAST(100.0 * AVG(CASE WHEN COALESCE(j.is_xborder_rail_hub, FALSE) THEN 1.0 ELSE 0.0 END) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) AS FLOAT) AS xborder_rail_hub_share_pct
    FROM tmp_exp_r12_joined j GROUP BY j.h3_res8 HAVING COUNT(*) FILTER (WHERE j.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')) > 0
),
dom AS (
    SELECT h3_res8::BIGINT AS h3_res8, country_iso2::VARCHAR AS country_iso2_dominant FROM (
        SELECT h3_res8, country_iso2, ROW_NUMBER() OVER (PARTITION BY h3_res8 ORDER BY COUNT(*) DESC, country_iso2 ASC) AS rn
        FROM tmp_exp_r12_joined WHERE qa_status_code IN ('OK', 'ENCLAVE_BARRIER') GROUP BY h3_res8, country_iso2
    ) WHERE rn = 1
),
cov AS (
    SELECT b.*, d.country_iso2_dominant, (COALESCE(ref.corridor_countries_cnt, 1) >= 2)::BOOLEAN AS is_border_hex,
           CAST(LEAST(1.0, GREATEST(0.0, b.active_cells_res12_cnt::DOUBLE / GREATEST(COALESCE(ref.corridor_cells_cnt, b.total_cnt), 1)::DOUBLE)) AS FLOAT) AS cell_coverage_ratio
    FROM base b JOIN dom d ON b.h3_res8 = d.h3_res8 LEFT JOIN tmp_exp_corridor_ref_r8 ref ON b.h3_res8 = ref.h3_res8
)
SELECT
    c.h3_res8, LOWER(printf('%x', c.h3_res8))::VARCHAR AS h3_res8_hex, CAST(h3_cell_to_lat_udf(c.h3_res8) AS FLOAT) AS lat, CAST(h3_cell_to_lng_udf(c.h3_res8) AS FLOAT) AS lon,
    c.country_iso2_dominant, c.is_border_hex, c.active_cells_res12_cnt, c.excluded_orphan_cells_cnt, c.enclave_barrier_cells_cnt, c.cell_coverage_ratio,
    (c.cell_coverage_ratio < 1.0 AND (c.is_border_hex OR c.cell_coverage_ratio < {partial_border_threshold}))::BOOLEAN AS is_partial_border_hex,
    c.n_buildings_sum, c.n_addresses_sum, c.n_bosa_units_sum, c.local_poi_cnt_sum, c.local_transit_stop_cnt_sum,
    c.data_confidence_score_avg, c.built_coverage_2d_avg, c.floor_area_ratio_3d_avg, c.calm_street_ratio_avg, c.true_canopy_ratio_avg, c.brand_affluence_score_avg, c.gravity_n3_urban_core_score_avg,
    c.tt1_rail_station_walk_s_med, c.tt1_rail_station_transit_s_med, c.tt1_n3_urban_core_transit_s_med, c.tt1_n3_urban_core_auto_s_med, c.dist_park_perim_m_med,
    c.xborder_local_share_pct, c.xborder_rail_hub_share_pct
FROM cov c ORDER BY c.h3_res8 ASC;
