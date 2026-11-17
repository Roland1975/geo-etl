-- core/sql/build_daas_index_res12/01_morpho_and_road_canopy.sql
-- VERSION ID: 01
-- [REG-SUPER-01] & [GLOBAL-ARC-25] H3 Res 9 3D BOSA urban morphology, road stress, dead-end ratio & green canopy.

CREATE OR REPLACE TEMP TABLE tmp_daas_morpho_res9 AS
WITH bld_r9_links AS (
    SELECT DISTINCT h3_res9, entity_id FROM tmp_bld_3d_enriched WHERE h3_res9 > 0
    UNION
    SELECT DISTINCT m.h3_res9, b.entity_id
    FROM (SELECT entity_id, unnest(magnet_ids) AS mag_id FROM tmp_bld_3d_enriched WHERE len(COALESCE(magnet_ids, [])) > 0) b
    JOIN tmp_road_magnets m ON b.mag_id = m.magnet_id
    WHERE m.h3_res9 > 0
),
bld_cell AS (
    SELECT l.h3_res9, b.entity_id, b.primary_cat, b.is_residential_locked, b.n_units, b.area_2d_m2, b.est_floors, b.bld_3d_conf
    FROM bld_r9_links l JOIN tmp_bld_3d_enriched b ON l.entity_id = b.entity_id
)
SELECT
    h3_res9,
    LEAST(1.0, ROUND(SUM(area_2d_m2) / {h3_res9_avg_area_m2}, 4))::DOUBLE AS built_coverage_2d,
    ROUND(SUM(area_2d_m2 * est_floors) / {h3_res9_avg_area_m2}, 4)::DOUBLE AS floor_area_ratio_3d,
    ROUND(COALESCE(STDDEV_POP(est_floors * {default_floor_height_m}) / NULLIF(AVG(est_floors * {default_floor_height_m}), 0.0), 0.0), 4)::DOUBLE AS height_harmony_cv,
    ROUND(COALESCE(
        SUM(CASE
            WHEN primary_cat = 'residential' OR is_residential_locked THEN area_2d_m2 * est_floors
            WHEN n_units > 0 THEN area_2d_m2 * GREATEST(est_floors - 1.0, 1.0)
            ELSE 0.0
        END) / NULLIF(SUM(area_2d_m2 * est_floors), 0.0),
        0.0
    ), 4)::DOUBLE AS residential_purity_3d,
    ROUND(COALESCE(SUM(area_2d_m2 * bld_3d_conf) / NULLIF(SUM(area_2d_m2), 0.0), {fb_conf_morpho}), 4)::DOUBLE AS conf_3d_morpho
FROM bld_cell
GROUP BY h3_res9;

CREATE OR REPLACE TEMP TABLE tmp_daas_road_canopy_res9 AS
WITH segs AS (
    SELECT
        h3_cell AS h3_res9,
        LOWER(COALESCE(CAST(misc.class AS VARCHAR), 'unclassified')) AS road_class,
        ST_Length(geometry) AS seg_len_m,
        COALESCE({speed_expr}, {default_speed_case_sql})::INTEGER AS eff_spd,
        COALESCE({cobble_expr}, FALSE) AS is_cobble,
        (0.5 * CAST({has_surf_expr} AS INT) + 0.5 * CAST({has_spd_expr} AS INT)) AS tag_conf
    FROM {road_src_expr}
    WHERE geometry IS NOT NULL AND LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) NOT IN ('service')
),
road_r9 AS (
    SELECT
        h3_res9,
        ROUND(COALESCE(SUM(seg_len_m) FILTER (WHERE road_class IN ('residential', 'living_street', 'pedestrian') OR eff_spd <= 30) / NULLIF(SUM(seg_len_m), 0.0), {fb_calm}), 4) AS calm_street_ratio,
        ROUND(COALESCE(SUM(seg_len_m * CASE
            WHEN road_class IN ('pedestrian', 'living_street') THEN 1.0
            WHEN road_class = 'residential' AND eff_spd <= 30 THEN 1.2
            WHEN road_class = 'tertiary' AND eff_spd <= 30 THEN 2.0
            WHEN road_class IN ('secondary', 'tertiary') THEN 2.8
            WHEN road_class = 'primary' THEN 3.5
            WHEN road_class IN ('motorway', 'trunk') OR eff_spd >= 70 THEN 4.0
            ELSE 2.0
        END) / NULLIF(SUM(seg_len_m), 0.0), {fb_stress}), 3) AS traffic_stress_index,
        ROUND(COALESCE(SUM(seg_len_m) FILTER (WHERE is_cobble) / NULLIF(SUM(seg_len_m), 0.0), 0.0), 4) AS cobblestone_ratio,
        ROUND(COALESCE(SUM(seg_len_m * tag_conf) / NULLIF(SUM(seg_len_m), 0.0), {fb_conf_road}), 4) AS conf_road_attrs
    FROM segs
    GROUP BY h3_res9
),
dead_ends AS ({dead_end_cte_sql}),
canopy AS (
    SELECT h3_res9, LEAST(1.0, ROUND(SUM(LEAST(area_m2, {h3_res9_avg_area_m2})) / {h3_res9_avg_area_m2}, 4)) AS true_canopy_ratio
    FROM tmp_canopy_lu
    WHERE h3_res9 > 0
    GROUP BY 1
)
SELECT
    r.h3_res9,
    r.calm_street_ratio,
    r.traffic_stress_index,
    COALESCE(d.dead_end_node_ratio, 0.0)::DOUBLE AS dead_end_node_ratio,
    r.cobblestone_ratio,
    COALESCE(c.true_canopy_ratio, 0.0)::DOUBLE AS true_canopy_ratio,
    r.conf_road_attrs
FROM road_r9 r
LEFT JOIN dead_ends d ON r.h3_res9 = d.h3_res9
LEFT JOIN canopy c ON r.h3_res9 = c.h3_res9;
