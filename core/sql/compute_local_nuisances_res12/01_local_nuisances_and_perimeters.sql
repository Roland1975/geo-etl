-- core/sql/compute_local_nuisances_res12/01_local_nuisances_and_perimeters.sql
-- [REG-SUPER-01], [REG-SUPER-02], [GLOBAL-ARC-49] & [GLOBAL-ARC-50] Mono-cell h3_res8 union + k=0 short-circuit + exact BBOX lower-bound halo pruning.

CREATE OR REPLACE TABLE {out_nuisances_table} AS
WITH r8_grid AS (
    SELECT DISTINCT h3_res8, unnest(h3_grid_disk_udf(h3_res8, {halo_ring_k}))::BIGINT AS nbr_r8
    FROM tmp_road_magnets WHERE h3_res8 > 0
),
layer_raw AS (
    SELECT 1::SMALLINT AS lid, r8, {fb_mw}::DOUBLE AS fb, geometry AS g FROM tmp_nuis_roads WHERE road_class IN ({mw_vals}) AND geometry IS NOT NULL
    UNION ALL SELECT 2::SMALLINT, r8, {fb_pr}::DOUBLE, geometry FROM tmp_nuis_roads WHERE road_class IN ({pr_vals}) AND geometry IS NOT NULL
    UNION ALL SELECT 3::SMALLINT, r8, {fb_rl}::DOUBLE, geometry FROM tmp_nuis_routes WHERE route_type IN ({rl_vals}) AND geometry IS NOT NULL
    UNION ALL SELECT 3::SMALLINT, r8, {fb_rl}::DOUBLE, ST_Boundary(geometry) FROM tmp_nuis_polys WHERE cls_val != '' AND cls_val IN ({rl_poly_cls_in}) AND geometry IS NOT NULL
    UNION ALL SELECT 4::SMALLINT, r8, {fb_tr}::DOUBLE, geometry FROM tmp_nuis_routes WHERE route_type IN ({tr_vals}) AND geometry IS NOT NULL
    UNION ALL SELECT 5::SMALLINT, r8, {fb_bu}::DOUBLE, geometry FROM tmp_nuis_routes WHERE route_type IN ({bu_vals}) AND geometry IS NOT NULL
    UNION ALL SELECT 6::SMALLINT, r8, {fb_in}::DOUBLE, geometry FROM tmp_nuis_polys WHERE (sub_cls IN ({in_vals}) OR cls_val IN ({in_vals})) AND geometry IS NOT NULL
    UNION ALL SELECT 7::SMALLINT, r8, {fb_nl}::DOUBLE, pt_3812 FROM tmp_nuis_pois WHERE (cat_1 IN ({nl_vals}) OR cat_2 IN ({nl_vals})) AND pt_3812 IS NOT NULL
    UNION ALL SELECT 8::SMALLINT, r8, {fb_pk}::DOUBLE, geometry FROM tmp_nuis_polys WHERE src_kind = 'base_land_use' AND (sub_cls IN ({pk_vals}) OR cls_val IN ({pk_vals})) AND geometry IS NOT NULL
    UNION ALL SELECT 9::SMALLINT, r8, {fb_cp}::DOUBLE, geometry FROM tmp_nuis_polys WHERE (sub_cls IN ({cp_vals}) OR cls_val IN ({cp_vals})) AND geometry IS NOT NULL
    UNION ALL SELECT 10::SMALLINT, r8, {fb_ae}::DOUBLE, geometry FROM tmp_nuis_polys WHERE (sub_cls IN ({ae_vals}) OR cls_val IN ({ae_vals})) AND geometry IS NOT NULL
),
layer_agg AS (
    SELECT lid, r8, fb, ST_Union_Agg(g) AS g FROM layer_raw GROUP BY 1, 2, 3
),
layer_r8 AS (
    SELECT lid, r8, fb, g, ST_XMin(g) AS xmin, ST_XMax(g) AS xmax, ST_YMin(g) AS ymin, ST_YMax(g) AS ymax
    FROM layer_agg WHERE g IS NOT NULL AND NOT ST_IsEmpty(g)
),
k0 AS (
    SELECT m.h3_res12, l.lid, LEAST(l.fb, ST_Distance(m.pt_0d_3812, l.g)) AS d0
    FROM tmp_road_magnets m JOIN layer_r8 l ON m.h3_res8 = l.r8
),
halo_d AS (
    SELECT m.h3_res12, l.lid, MIN(ST_Distance(m.pt_0d_3812, l.g)) AS dh
    FROM tmp_road_magnets m
    JOIN r8_grid g ON m.h3_res8 = g.h3_res8 AND g.nbr_r8 != m.h3_res8
    JOIN layer_r8 l ON g.nbr_r8 = l.r8
    LEFT JOIN k0 ON m.h3_res12 = k0.h3_res12 AND l.lid = k0.lid
    WHERE SQRT(
        GREATEST(0.0, l.xmin - m.x_3812, m.x_3812 - l.xmax) * GREATEST(0.0, l.xmin - m.x_3812, m.x_3812 - l.xmax) +
        GREATEST(0.0, l.ymin - m.y_3812, m.y_3812 - l.ymax) * GREATEST(0.0, l.ymin - m.y_3812, m.y_3812 - l.ymax)
    ) < COALESCE(k0.d0, l.fb)
    GROUP BY 1, 2
),
best_d AS (
    SELECT h3_res12, lid, MIN(d) AS d FROM (
        SELECT h3_res12, lid, d0 AS d FROM k0
        UNION ALL SELECT h3_res12, lid, dh AS d FROM halo_d
    ) GROUP BY 1, 2
),
pivoted AS (
    SELECT h3_res12,
        MIN(d) FILTER (WHERE lid = 1) AS d1, MIN(d) FILTER (WHERE lid = 2) AS d2,
        MIN(d) FILTER (WHERE lid = 3) AS d3, MIN(d) FILTER (WHERE lid = 4) AS d4,
        MIN(d) FILTER (WHERE lid = 5) AS d5, MIN(d) FILTER (WHERE lid = 6) AS d6,
        MIN(d) FILTER (WHERE lid = 7) AS d7, MIN(d) FILTER (WHERE lid = 8) AS d8,
        MIN(d) FILTER (WHERE lid = 9) AS d9, MIN(d) FILTER (WHERE lid = 10) AS d10
    FROM best_d GROUP BY 1
)
SELECT
    m.magnet_id::VARCHAR AS magnet_id, m.h3_res12::BIGINT AS h3_res12,
    m.h3_res9::BIGINT AS h3_res9, m.h3_res8::BIGINT AS h3_res8,
    ROUND(LEAST({fb_mw}, COALESCE(p.d1, {fb_mw})), 1)::DOUBLE AS dist_motorway_track_m,
    ROUND(LEAST({fb_pr}, COALESCE(p.d2, {fb_pr})), 1)::DOUBLE AS dist_primary_track_m,
    ROUND(LEAST({fb_rl}, COALESCE(p.d3, {fb_rl})), 1)::DOUBLE AS dist_rail_track_m,
    ROUND(LEAST({fb_tr}, COALESCE(p.d4, {fb_tr})), 1)::DOUBLE AS dist_tram_track_m,
    ROUND(LEAST({fb_bu}, COALESCE(p.d5, {fb_bu})), 1)::DOUBLE AS dist_bus_route_m,
    ROUND(LEAST({fb_in}, COALESCE(p.d6, {fb_in})), 1)::DOUBLE AS dist_industrial_m,
    ROUND(LEAST({fb_nl}, COALESCE(p.d7, {fb_nl})), 1)::DOUBLE AS dist_nightlife_m,
    ROUND(LEAST({fb_pk}, COALESCE(p.d8, {fb_pk})), 1)::DOUBLE AS dist_park_perim_m,
    ROUND(LEAST({fb_cp}, COALESCE(p.d9, {fb_cp})), 1)::DOUBLE AS dist_campus_perim_m,
    ROUND(LEAST({fb_ae}, COALESCE(p.d10, {fb_ae})), 1)::DOUBLE AS dist_aerodrome_perim_m
FROM tmp_road_magnets m LEFT JOIN pivoted p ON m.h3_res12 = p.h3_res12
ORDER BY m.h3_res12 ASC;
