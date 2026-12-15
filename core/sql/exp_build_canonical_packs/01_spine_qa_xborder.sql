-- core/sql/exp_build_canonical_packs/01_spine_qa_xborder.sql
-- [REG-EXP-01] [GLOBAL-ARC-10] [GLOBAL-ARC-20] [GLOBAL-ARC-49] [GLOBAL-ARC-51] Autonomous SPINE QA, cross-border flags & GTFS reach.

CREATE OR REPLACE TEMP TABLE tmp_exp_r8_countries AS
SELECT h3_to_parent_macro(h3_cell, 8)::BIGINT AS h3_res8, COUNT(DISTINCT NULLIF(NULLIF(TRIM(country_iso2), ''), '*'))::INTEGER AS n_countries_r8
FROM {div_bridge_expr}
WHERE NULLIF(NULLIF(TRIM(country_iso2), ''), '*') IS NOT NULL
GROUP BY 1;

CREATE OR REPLACE TEMP TABLE tmp_exp_gtfs_reach AS
SELECT
    w.h3_res12::BIGINT AS h3_res12,
    ({gtfs_surf_expr})::INTEGER AS n_gtfs_surf,
    ({gtfs_tc_expr})::INTEGER AS n_gtfs_tc,
    ({gtfs_metro_10m_ped_expr})::INTEGER AS gtfs_metro_stops_10m_ped_cnt,
    ({gtfs_tram_10m_ped_expr})::INTEGER AS gtfs_tram_stops_10m_ped_cnt,
    ({gtfs_rail_15m_ped_expr})::INTEGER AS gtfs_rail_stops_15m_ped_cnt,
    ({gtfs_rail_30m_auto_expr})::INTEGER AS gtfs_rail_stops_30m_auto_cnt,
    ({gtfs_bus_10m_ped_expr})::INTEGER AS gtfs_bus_stops_10m_ped_cnt,
    ({gtfs_distinct_ops_10m_walk_expr})::INTEGER AS gtfs_distinct_operators_10m_walk_cnt
FROM {wide_count_expr} w;

CREATE OR REPLACE TEMP TABLE tmp_exp_tgrid AS
WITH all_targets AS (
    SELECT tuple_slug::VARCHAR AS tuple_slug, x_3812::DOUBLE AS tx, y_3812::DOUBLE AS ty, walk_s_m::VARCHAR AS walk_s_m, tc_s_m::VARCHAR AS tc_s_m FROM {targets_0d_expr} WHERE x_3812 IS NOT NULL AND y_3812 IS NOT NULL
    UNION ALL SELECT tuple_slug::VARCHAR, x_3812::DOUBLE, y_3812::DOUBLE, walk_s_m::VARCHAR, tc_s_m::VARCHAR FROM {targets_1d_expr} WHERE x_3812 IS NOT NULL AND y_3812 IS NOT NULL
    UNION ALL SELECT tuple_slug::VARCHAR, x_3812::DOUBLE, y_3812::DOUBLE, walk_s_m::VARCHAR, tc_s_m::VARCHAR FROM {targets_2d_s1_expr} WHERE x_3812 IS NOT NULL AND y_3812 IS NOT NULL
    UNION ALL SELECT tuple_slug::VARCHAR, x_3812::DOUBLE, y_3812::DOUBLE, walk_s_m::VARCHAR, tc_s_m::VARCHAR FROM {targets_2d_sn_expr} WHERE x_3812 IS NOT NULL AND y_3812 IS NOT NULL
),
elig_targets AS (
    SELECT
        t.tuple_slug, t.tx, t.ty,
        (CASE WHEN rt.tuple_slug IS NOT NULL THEN TRIM(rt.walk_s_m) ELSE COALESCE(NULLIF(TRIM(t.walk_s_m), ''), '0:0') END != '0:0')::BOOLEAN AS elig_ped,
        (CASE WHEN rt.tuple_slug IS NOT NULL THEN TRIM(rt.tc_s_m) ELSE COALESCE(NULLIF(TRIM(t.tc_s_m), ''), '0:0') END != '0:0')::BOOLEAN AS elig_tc
    FROM all_targets t
    LEFT JOIN tmp_cfg_routing_tuples_exp rt ON t.tuple_slug = rt.tuple_slug
)
SELECT DISTINCT f.tx, f.ty, f.elig_ped, f.elig_tc, (FLOOR(f.tx / 1000.0)::BIGINT + dx.dx) AS gx, (FLOOR(f.ty / 1000.0)::BIGINT + dy.dy) AS gy
FROM elig_targets f
CROSS JOIN (VALUES (-1), (0), (1)) dx(dx)
CROSS JOIN (VALUES (-1), (0), (1)) dy(dy)
WHERE f.elig_ped OR f.elig_tc;

CREATE OR REPLACE TEMP TABLE tmp_exp_spatial_orphans AS
WITH pop_grid AS (
    SELECT h3_res12::BIGINT AS h3_res12, ox::DOUBLE AS ox, oy::DOUBLE AS oy, has_t::BOOLEAN AS has_t, has_p::BOOLEAN AS has_p, FLOOR(ox / 1000.0)::BIGINT AS gx, FLOOR(oy / 1000.0)::BIGINT AS gy
    FROM tmp_exp_pop_flags
    WHERE NOT has_t OR NOT has_p
)
SELECT o.h3_res12::BIGINT AS h3_res12, BOOL_OR((NOT o.has_t) AND t.elig_tc)::BOOLEAN AS is_orph_tc, BOOL_OR((NOT o.has_p) AND t.elig_ped)::BOOLEAN AS is_orph_ped
FROM pop_grid o
JOIN tmp_exp_tgrid t ON o.gx = t.gx AND o.gy = t.gy
WHERE ((o.ox - t.tx) * (o.ox - t.tx) + (o.oy - t.ty) * (o.oy - t.ty)) < 1000000.0
  AND (((NOT o.has_t) AND t.elig_tc) OR ((NOT o.has_p) AND t.elig_ped))
GROUP BY 1;

CREATE OR REPLACE TEMP TABLE tmp_exp_spine_qa AS
SELECT
    w.h3_res12::BIGINT AS h3_res12, LOWER(printf('%x', w.h3_res12))::VARCHAR AS h3_res12_hex,
    COALESCE(m.h3_res9, w.h3_res9)::BIGINT AS h3_res9, COALESCE(m.h3_res8, w.h3_res8)::BIGINT AS h3_res8,
    CAST(h3_cell_to_lat_udf(w.h3_res12) AS FLOAT) AS lat, CAST(h3_cell_to_lng_udf(w.h3_res12) AS FLOAT) AS lon,
    COALESCE(NULLIF(TRIM(dl.country_iso2), ''), 'UNKNOWN')::VARCHAR AS country_iso2,
    COALESCE(NULLIF(TRIM(dl.language_zone), ''), 'UNKNOWN')::VARCHAR AS language_zone,
    dl.region_scope::VARCHAR AS region_scope, dl.region_local::VARCHAR AS region_name,
    dl.admin_local::VARCHAR AS admin_province_name,
    CASE
        WHEN dl.country_iso2 = 'DE' AND dl.admin_local IS NOT NULL
             AND dl.admin_local NOT ILIKE '%kreis%' AND dl.admin_local NOT ILIKE 'Städteregion%' AND dl.admin_local NOT ILIKE 'Regionalverband%'
             THEN dl.admin_local
        WHEN dl.country_iso2 = 'LU' THEN COALESCE(NULLIF(TRIM(dl.locality_fr), ''), dl.locality_local)
        ELSE dl.locality_local
    END::VARCHAR AS municipality_name,
    dl.neighborhood_local::VARCHAR AS district_name, m.postcode::VARCHAR AS postcode,
    COALESCE(m.street_fr, m.street_nl)::VARCHAR AS street_name,
    (COALESCE(r8.n_countries_r8, 0) >= 2 OR COALESCE(g.n_gtfs_surf, 0) >= 2)::BOOLEAN AS is_xborder_local,
    (COALESCE(g.n_gtfs_tc, 0) >= 2 AND NOT (COALESCE(r8.n_countries_r8, 0) >= 2 OR COALESCE(g.n_gtfs_surf, 0) >= 2))::BOOLEAN AS is_xborder_rail_hub,
    CAST(ROUND(m.daas_confidence_score, 4) AS FLOAT) AS data_confidence_score,
    CAST(ROUND(m.conf_3d_morpho, 4) AS FLOAT) AS conf_3d_morpho, CAST(ROUND(m.conf_road_attrs, 4) AS FLOAT) AS conf_road_attrs,
    CASE
        WHEN COALESCE(o.is_orph_tc, FALSE) AND COALESCE(o.is_orph_ped, FALSE) THEN 'QA_ROUTING_ORPHAN_DUAL'
        WHEN COALESCE(o.is_orph_tc, FALSE) THEN 'QA_ROUTING_ORPHAN_TC'
        WHEN COALESCE(o.is_orph_ped, FALSE) THEN 'QA_ROUTING_ORPHAN_PED'
        WHEN COALESCE(m.div_hash_id, 0) = 0 THEN 'QA_MISSING_ADMIN'
        WHEN COALESCE(t.circuity_walk, 0.0) >= 3.5 OR COALESCE(t.barrier_ratio_park_walk, 0.0) >= 3.0 THEN 'ENCLAVE_BARRIER'
        ELSE 'OK'
    END::VARCHAR AS qa_status_code,
    ST_XMin(m.geometry)::DOUBLE AS ox, ST_YMin(m.geometry)::DOUBLE AS oy
FROM {wide_count_expr} w
LEFT JOIN {magnet_index_expr} m ON w.h3_res12 = m.h3_res12
LEFT JOIN {div_lookup_expr} dl ON m.div_hash_id = dl.div_hash_id
LEFT JOIN {tt_matrix_expr} t ON w.h3_res12 = t.h3_res12
LEFT JOIN tmp_exp_r8_countries r8 ON COALESCE(m.h3_res8, w.h3_res8) = r8.h3_res8
LEFT JOIN tmp_exp_gtfs_reach g ON w.h3_res12 = g.h3_res12
LEFT JOIN tmp_exp_spatial_orphans o ON w.h3_res12 = o.h3_res12;
