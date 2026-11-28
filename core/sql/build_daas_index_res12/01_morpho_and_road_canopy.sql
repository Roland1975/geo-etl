-- core/sql/build_daas_index_res12/01_morpho_and_road_canopy.sql
-- [REG-SUPER-01], [REG-SUPER-02] & [GLOBAL-ARC-25] H3 Res 9 3D BOSA urban morphology, road stress, dead-end ratio & green canopy.

CREATE OR REPLACE TEMP TABLE tmp_daas_morpho_res9 AS
WITH bld_r9_links AS (
    SELECT DISTINCT h3_res9, entity_id FROM tmp_bld_3d_enriched WHERE h3_res9 > 0
    UNION
    SELECT DISTINCT m.h3_res9, b.entity_id
    FROM (SELECT entity_id, unnest(magnet_ids) AS mag_id FROM tmp_bld_3d_enriched WHERE len(COALESCE(magnet_ids, [])) > 0) b
    JOIN tmp_road_magnets m ON b.mag_id = m.magnet_id
    WHERE m.h3_res9 > 0
),
cal_l1 AS (SELECT country_iso2, region_scope, subtype, bld_class, med_floor_height_m AS fh FROM tmp_ov_bld_3d_cal WHERE n_total_entities >= 5),
cal_l2 AS (SELECT country_iso2, region_scope, subtype, SUM(med_floor_height_m * n_total_entities) / NULLIF(SUM(n_total_entities), 0) AS fh FROM tmp_ov_bld_3d_cal GROUP BY 1, 2, 3),
cal_l3 AS (SELECT country_iso2, subtype, bld_class, SUM(med_floor_height_m * n_total_entities) / NULLIF(SUM(n_total_entities), 0) AS fh FROM tmp_ov_bld_3d_cal GROUP BY 1, 2, 3),
cal_l4 AS (SELECT country_iso2, subtype, SUM(med_floor_height_m * n_total_entities) / NULLIF(SUM(n_total_entities), 0) AS fh FROM tmp_ov_bld_3d_cal GROUP BY 1, 2),
bld_cell_h AS (
    SELECT l.h3_res9, b.entity_id, b.primary_cat, b.is_residential_locked, b.n_units, b.area_2d_m2, b.est_floors, b.bld_3d_conf,
        {bld_raw_h_expr}::DOUBLE AS raw_h_m, {bld_raw_fl_expr}::INTEGER AS raw_fl,
        COALESCE(c1.fh, c2.fh, c3.fh, c4.fh, {default_floor_height_m})::DOUBLE AS floor_h_m
    FROM bld_r9_links l JOIN tmp_bld_3d_enriched b ON l.entity_id = b.entity_id
    LEFT JOIN tmp_ov_div_h3_res9 dv ON l.h3_res9 = dv.h3_res9
    LEFT JOIN cal_l1 c1 ON COALESCE(dv.country_iso2, '{default_country_iso2}') = c1.country_iso2 AND COALESCE(dv.region_scope, '{default_region_scope}') = c1.region_scope AND {bld_sub_expr} = c1.subtype AND {bld_cls_expr} = c1.bld_class
    LEFT JOIN cal_l2 c2 ON COALESCE(dv.country_iso2, '{default_country_iso2}') = c2.country_iso2 AND COALESCE(dv.region_scope, '{default_region_scope}') = c2.region_scope AND {bld_sub_expr} = c2.subtype
    LEFT JOIN cal_l3 c3 ON COALESCE(dv.country_iso2, '{default_country_iso2}') = c3.country_iso2 AND {bld_sub_expr} = c3.subtype AND {bld_cls_expr} = c3.bld_class
    LEFT JOIN cal_l4 c4 ON COALESCE(dv.country_iso2, '{default_country_iso2}') = c4.country_iso2 AND {bld_sub_expr} = c4.subtype
),
bld_cell AS (
    SELECT h3_res9, primary_cat, is_residential_locked, n_units, area_2d_m2, bld_3d_conf,
        CASE WHEN (raw_fl IS NULL OR raw_fl <= 0) AND raw_h_m > 0 THEN GREATEST(1.0, ROUND(raw_h_m / floor_h_m)) ELSE est_floors END::DOUBLE AS eff_floors,
        CASE WHEN raw_h_m > 0 THEN raw_h_m ELSE (CASE WHEN (raw_fl IS NULL OR raw_fl <= 0) AND raw_h_m > 0 THEN GREATEST(1.0, ROUND(raw_h_m / floor_h_m)) ELSE est_floors END) * floor_h_m END::DOUBLE AS est_height_m
    FROM bld_cell_h
)
SELECT
    h3_res9,
    LEAST(1.0, ROUND(SUM(area_2d_m2) / {h3_res9_avg_area_m2}, 4))::DOUBLE AS built_coverage_2d,
    ROUND(SUM(area_2d_m2 * eff_floors) / {h3_res9_avg_area_m2}, 4)::DOUBLE AS floor_area_ratio_3d,
    ROUND(COALESCE(STDDEV_POP(est_height_m) / NULLIF(AVG(est_height_m), 0.0), 0.0), 4)::DOUBLE AS height_harmony_cv,
    ROUND(COALESCE(
        SUM(CASE
            WHEN primary_cat = '{res_primary_cat}' OR is_residential_locked THEN area_2d_m2 * eff_floors
            WHEN n_units > 0 THEN area_2d_m2 * GREATEST(eff_floors - {mixed_ground_floor_offset}, {mixed_min_res_floors})
            ELSE 0.0
        END) / NULLIF(SUM(area_2d_m2 * eff_floors), 0.0),
        0.0
    ), 4)::DOUBLE AS residential_purity_3d,
    ROUND(COALESCE(SUM(area_2d_m2 * bld_3d_conf) / NULLIF(SUM(area_2d_m2), 0.0), {fb_conf_morpho}), 4)::DOUBLE AS conf_3d_morpho
FROM bld_cell
GROUP BY h3_res9;

CREATE OR REPLACE TEMP TABLE tmp_daas_road_canopy_res9 AS
WITH segs AS (
    SELECT
        r.h3_cell AS h3_res9,
        LOWER(TRIM(cfg.road_class)) AS road_class,
        (LOWER(TRIM(cfg.is_calm_class)) = 'true') AS is_calm_cls,
        CAST(TRIM(cfg.stress_weight_base) AS DOUBLE) AS w_base,
        CAST(TRIM(cfg.stress_weight_30kmh) AS DOUBLE) AS w_30,
        ST_Length(r.geometry) AS seg_len_m,
        COALESCE({speed_expr}, cs.speed_kmh, CAST(TRIM(cfg.default_speed_kmh) AS INTEGER))::INTEGER AS eff_spd,
        COALESCE({cobble_expr}, FALSE) AS is_cobble,
        ({conf_road_w_surf} * CAST({has_surf_expr} AS INT) + {conf_road_w_spd} * CAST({has_spd_expr} AS INT)) AS tag_conf
    FROM {road_src_expr} r
    JOIN tmp_cfg_road_magnets cfg
      ON (CASE WHEN LOWER(COALESCE(CAST(r.misc.class AS VARCHAR), '')) IN (SELECT LOWER(TRIM(road_class)) FROM tmp_cfg_road_magnets WHERE LOWER(TRIM(enabled)) = 'true' AND TRIM(highway_entry_rule_enum) = 'AXIS_SAMPLE_RES11')
                    AND {road_subclass_expr} = 'link'
               THEN LOWER(CAST(r.misc.class AS VARCHAR)) || '_link'
               ELSE LOWER(COALESCE(CAST(r.misc.class AS VARCHAR), 'unclassified')) END) = LOWER(TRIM(cfg.road_class))
    LEFT JOIN tmp_ov_div_h3_res9 dv ON r.h3_cell = dv.h3_res9
    LEFT JOIN tmp_road_country_speeds cs ON LOWER(TRIM(cfg.road_class)) = cs.road_class AND COALESCE(dv.country_iso2, '{default_country_iso2}') = cs.country_iso2
    WHERE r.geometry IS NOT NULL AND LOWER(TRIM(cfg.enabled)) = 'true'
      AND {road_subclass_expr} NOT IN ({exclude_road_subclasses_in})
),
road_r9 AS (
    SELECT
        h3_res9,
        ROUND(COALESCE(SUM(seg_len_m) FILTER (WHERE is_calm_cls OR eff_spd <= {calm_max_speed_kmh}) / NULLIF(SUM(seg_len_m), 0.0), {fb_calm}), 4) AS calm_street_ratio,
        ROUND(COALESCE(SUM(seg_len_m * CASE WHEN eff_spd <= {calm_max_speed_kmh} THEN w_30 ELSE w_base END) / NULLIF(SUM(seg_len_m), 0.0), {fb_stress}), 3) AS traffic_stress_index,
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
