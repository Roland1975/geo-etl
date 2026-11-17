-- core/sql/compute_local_nuisances_res12/01_local_nuisances_and_perimeters.sql
-- VERSION ID: 02
-- [REG-SUPER-01], [REG-SUPER-02], [GLOBAL-ARC-49] & [GLOBAL-ARC-50] Vectorized h3_res8 halo 1D_TRACE, 2D_POLY_BOUNDARY & 0D_POINT_CLUSTER distances.

CREATE OR REPLACE TABLE {out_nuisances_table} AS
WITH r8_grid AS (
    SELECT DISTINCT h3_res8, unnest(h3_grid_disk_udf(h3_res8, {halo_ring_k}))::BIGINT AS nbr_r8
    FROM tmp_road_magnets WHERE h3_res8 > 0
),
mw_r8 AS (
    SELECT r8, ST_Union_Agg(geometry) AS g FROM tmp_nuis_roads
    WHERE road_class IN ({mw_vals}) AND geometry IS NOT NULL GROUP BY 1
),
pr_r8 AS (
    SELECT r8, ST_Union_Agg(geometry) AS g FROM tmp_nuis_roads
    WHERE road_class IN ({pr_vals}) AND geometry IS NOT NULL GROUP BY 1
),
rl_r8 AS (
    SELECT r8, ST_Union_Agg(g) AS g FROM (
        SELECT r8, geometry AS g FROM tmp_nuis_routes WHERE route_type IN ({rl_vals}) AND geometry IS NOT NULL
        UNION ALL SELECT r8, ST_Boundary(geometry) AS g FROM tmp_nuis_polys WHERE cls_val = 'railway' AND geometry IS NOT NULL
    ) GROUP BY 1
),
tr_r8 AS (
    SELECT r8, ST_Union_Agg(geometry) AS g FROM tmp_nuis_routes
    WHERE route_type IN ({tr_vals}) AND geometry IS NOT NULL GROUP BY 1
),
bu_r8 AS (
    SELECT r8, ST_Union_Agg(geometry) AS g FROM tmp_nuis_routes
    WHERE route_type IN ({bu_vals}) AND geometry IS NOT NULL GROUP BY 1
),
in_r8 AS (
    SELECT r8, ST_Union_Agg(geometry) AS g_poly, ST_Union_Agg(ST_Boundary(geometry)) AS g_bnd
    FROM tmp_nuis_polys
    WHERE (sub_cls IN ({in_vals}) OR cls_val IN ({in_vals})) AND geometry IS NOT NULL GROUP BY 1
),
nl_r8 AS (
    SELECT r8, ST_Union_Agg(pt_3812) AS g FROM tmp_nuis_pois
    WHERE (cat_1 IN ({nl_vals}) OR cat_2 IN ({nl_vals})) AND pt_3812 IS NOT NULL GROUP BY 1
),
pk_r8 AS (
    SELECT r8, ST_Union_Agg(geometry) AS g_poly, ST_Union_Agg(ST_Boundary(geometry)) AS g_bnd
    FROM tmp_nuis_polys
    WHERE src_kind = 'base_land_use' AND (sub_cls IN ({pk_vals}) OR cls_val IN ({pk_vals})) AND geometry IS NOT NULL GROUP BY 1
),
cp_r8 AS (
    SELECT r8, ST_Union_Agg(geometry) AS g_poly, ST_Union_Agg(ST_Boundary(geometry)) AS g_bnd
    FROM tmp_nuis_polys
    WHERE (sub_cls IN ({cp_vals}) OR cls_val IN ({cp_vals})) AND geometry IS NOT NULL GROUP BY 1
),
ae_r8 AS (
    SELECT r8, ST_Union_Agg(geometry) AS g_poly, ST_Union_Agg(ST_Boundary(geometry)) AS g_bnd
    FROM tmp_nuis_polys
    WHERE (sub_cls IN ({ae_vals}) OR cls_val IN ({ae_vals})) AND geometry IS NOT NULL GROUP BY 1
),
local_u AS (
    SELECT g.h3_res8,
        ST_Union_Agg(mw.g) AS g_mw,
        ST_Union_Agg(pr.g) AS g_pr,
        ST_Union_Agg(rl.g) AS g_rl,
        ST_Union_Agg(tr.g) AS g_tr,
        ST_Union_Agg(bu.g) AS g_bu,
        ST_Union_Agg(ib.g_poly) AS p_in, ST_Union_Agg(ib.g_bnd) AS b_in,
        ST_Union_Agg(nl.g) AS g_nl,
        ST_Union_Agg(pk.g_poly) AS p_pk, ST_Union_Agg(pk.g_bnd) AS b_pk,
        ST_Union_Agg(cp.g_poly) AS p_cp, ST_Union_Agg(cp.g_bnd) AS b_cp,
        ST_Union_Agg(ae.g_poly) AS p_ae, ST_Union_Agg(ae.g_bnd) AS b_ae
    FROM r8_grid g
    LEFT JOIN mw_r8 mw ON g.nbr_r8 = mw.r8
    LEFT JOIN pr_r8 pr ON g.nbr_r8 = pr.r8
    LEFT JOIN rl_r8 rl ON g.nbr_r8 = rl.r8
    LEFT JOIN tr_r8 tr ON g.nbr_r8 = tr.r8
    LEFT JOIN bu_r8 bu ON g.nbr_r8 = bu.r8
    LEFT JOIN in_r8 ib ON g.nbr_r8 = ib.r8
    LEFT JOIN nl_r8 nl ON g.nbr_r8 = nl.r8
    LEFT JOIN pk_r8 pk ON g.nbr_r8 = pk.r8
    LEFT JOIN cp_r8 cp ON g.nbr_r8 = cp.r8
    LEFT JOIN ae_r8 ae ON g.nbr_r8 = ae.r8
    GROUP BY 1
)
SELECT
    m.magnet_id::VARCHAR AS magnet_id,
    m.h3_res12::BIGINT AS h3_res12,
    m.h3_res9::BIGINT AS h3_res9,
    m.h3_res8::BIGINT AS h3_res8,
    ROUND(COALESCE(CASE WHEN u.g_mw IS NOT NULL AND NOT ST_IsEmpty(u.g_mw) THEN LEAST({fb_mw}, ST_Distance(m.pt_0d_3812, u.g_mw)) END, {fb_mw}), 1)::DOUBLE AS dist_motorway_track_m,
    ROUND(COALESCE(CASE WHEN u.g_pr IS NOT NULL AND NOT ST_IsEmpty(u.g_pr) THEN LEAST({fb_pr}, ST_Distance(m.pt_0d_3812, u.g_pr)) END, {fb_pr}), 1)::DOUBLE AS dist_primary_track_m,
    ROUND(COALESCE(CASE WHEN u.g_rl IS NOT NULL AND NOT ST_IsEmpty(u.g_rl) THEN LEAST({fb_rl}, ST_Distance(m.pt_0d_3812, u.g_rl)) END, {fb_rl}), 1)::DOUBLE AS dist_rail_track_m,
    ROUND(COALESCE(CASE WHEN u.g_tr IS NOT NULL AND NOT ST_IsEmpty(u.g_tr) THEN LEAST({fb_tr}, ST_Distance(m.pt_0d_3812, u.g_tr)) END, {fb_tr}), 1)::DOUBLE AS dist_tram_track_m,
    ROUND(COALESCE(CASE WHEN u.g_bu IS NOT NULL AND NOT ST_IsEmpty(u.g_bu) THEN LEAST({fb_bu}, ST_Distance(m.pt_0d_3812, u.g_bu)) END, {fb_bu}), 1)::DOUBLE AS dist_bus_route_m,
    ROUND(COALESCE(CASE WHEN u.p_in IS NOT NULL AND NOT ST_IsEmpty(u.p_in) AND ST_Within(m.pt_0d_3812, u.p_in) THEN 0.0 WHEN u.b_in IS NOT NULL AND NOT ST_IsEmpty(u.b_in) THEN LEAST({fb_in}, ST_Distance(m.pt_0d_3812, u.b_in)) WHEN u.p_in IS NOT NULL AND NOT ST_IsEmpty(u.p_in) THEN LEAST({fb_in}, ST_Distance(m.pt_0d_3812, u.p_in)) END, {fb_in}), 1)::DOUBLE AS dist_industrial_m,
    ROUND(COALESCE(CASE WHEN u.g_nl IS NOT NULL AND NOT ST_IsEmpty(u.g_nl) THEN LEAST({fb_nl}, ST_Distance(m.pt_0d_3812, u.g_nl)) END, {fb_nl}), 1)::DOUBLE AS dist_nightlife_m,
    ROUND(COALESCE(CASE WHEN u.p_pk IS NOT NULL AND NOT ST_IsEmpty(u.p_pk) AND ST_Within(m.pt_0d_3812, u.p_pk) THEN 0.0 WHEN u.b_pk IS NOT NULL AND NOT ST_IsEmpty(u.b_pk) THEN LEAST({fb_pk}, ST_Distance(m.pt_0d_3812, u.b_pk)) WHEN u.p_pk IS NOT NULL AND NOT ST_IsEmpty(u.p_pk) THEN LEAST({fb_pk}, ST_Distance(m.pt_0d_3812, u.p_pk)) END, {fb_pk}), 1)::DOUBLE AS dist_park_perim_m,
    ROUND(COALESCE(CASE WHEN u.p_cp IS NOT NULL AND NOT ST_IsEmpty(u.p_cp) AND ST_Within(m.pt_0d_3812, u.p_cp) THEN 0.0 WHEN u.b_cp IS NOT NULL AND NOT ST_IsEmpty(u.b_cp) THEN LEAST({fb_cp}, ST_Distance(m.pt_0d_3812, u.b_cp)) WHEN u.p_cp IS NOT NULL AND NOT ST_IsEmpty(u.p_cp) THEN LEAST({fb_cp}, ST_Distance(m.pt_0d_3812, u.p_cp)) END, {fb_cp}), 1)::DOUBLE AS dist_campus_perim_m,
    ROUND(COALESCE(CASE WHEN u.p_ae IS NOT NULL AND NOT ST_IsEmpty(u.p_ae) AND ST_Within(m.pt_0d_3812, u.p_ae) THEN 0.0 WHEN u.b_ae IS NOT NULL AND NOT ST_IsEmpty(u.b_ae) THEN LEAST({fb_ae}, ST_Distance(m.pt_0d_3812, u.b_ae)) WHEN u.p_ae IS NOT NULL AND NOT ST_IsEmpty(u.p_ae) THEN LEAST({fb_ae}, ST_Distance(m.pt_0d_3812, u.p_ae)) END, {fb_ae}), 1)::DOUBLE AS dist_aerodrome_perim_m
FROM tmp_road_magnets m LEFT JOIN local_u u ON m.h3_res8 = u.h3_res8
ORDER BY m.h3_res12 ASC;
