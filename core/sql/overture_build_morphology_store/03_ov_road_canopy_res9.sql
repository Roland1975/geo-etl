-- core/sql/overture_build_morphology_store/03_ov_road_canopy_res9.sql
-- [REG-DL-03], [REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-49] & [GLOBAL-ARC-50] Dataset-scoped H3 Res 9 road canopy, traffic stress, dead-end ratio, cobblestone & green canopy (7c 1NF, Z-Order h3_res9 ASC).

CREATE OR REPLACE TABLE {out_road_canopy_table} AS
WITH raw_r AS (
    SELECT
        id::VARCHAR AS seg_id,
        COALESCE(h3_latlng_to_cell_udf(ST_Y(ST_Centroid({rd_geom_wgs})), ST_X(ST_Centroid({rd_geom_wgs})), 9), 0)::BIGINT AS h3_res9,
        ST_Length(ST_Transform({rd_geom_wgs}, 'OGC:CRS84', '{metric_crs}', true))::DOUBLE AS seg_len_m,
        {rd_class_expr} AS raw_cls,
        {rd_subclass_expr} AS raw_sub,
        {speed_expr}::INTEGER AS raw_spd,
        {cobble_expr}::BOOLEAN AS is_cobble,
        {has_surf_expr}::BOOLEAN AS has_surf,
        {has_spd_expr}::BOOLEAN AS has_spd,
        {rd_connectors_expr} AS connectors
    FROM {raw_roads_expr}
    WHERE geometry IS NOT NULL
),
segs AS (
    SELECT
        r.h3_res9,
        (LOWER(TRIM(cfg.is_calm_class)) = 'true') AS is_calm_cls,
        CAST(TRIM(cfg.stress_weight_base) AS DOUBLE) AS w_base,
        CAST(TRIM(cfg.stress_weight_30kmh) AS DOUBLE) AS w_30,
        r.seg_len_m,
        COALESCE(r.raw_spd, cs.speed_kmh, CAST(TRIM(cfg.default_speed_kmh) AS INTEGER))::INTEGER AS eff_spd,
        COALESCE(r.is_cobble, FALSE) AS is_cobble,
        ({conf_road_w_surf} * CAST(r.has_surf AS INT) + {conf_road_w_spd} * CAST(r.has_spd AS INT)) AS tag_conf
    FROM raw_r r
    JOIN tmp_cfg_road_magnets_50 cfg
      ON (CASE WHEN COALESCE(r.raw_cls, '') IN ({axis_in}) AND r.raw_sub = 'link'
               THEN r.raw_cls || '_link' ELSE COALESCE(r.raw_cls, 'unclassified') END) = LOWER(TRIM(cfg.road_class))
    LEFT JOIN tmp_ov_div_h3_res9_50 dv ON r.h3_res9 = dv.h3_res9
    LEFT JOIN tmp_road_country_speeds_50 cs
      ON LOWER(TRIM(cfg.road_class)) = cs.road_class AND COALESCE(dv.country_iso2, '{default_country_iso2}') = cs.country_iso2
    WHERE LOWER(TRIM(cfg.enabled)) = 'true' AND r.raw_sub NOT IN ({exclude_road_subclasses_in})
),
road_r9 AS (
    SELECT
        h3_res9,
        ROUND(COALESCE(SUM(seg_len_m) FILTER (WHERE is_calm_cls OR eff_spd <= {calm_max_speed_kmh}) / NULLIF(SUM(seg_len_m), 0.0), {fb_calm}), 4)::DOUBLE AS calm_street_ratio,
        ROUND(COALESCE(SUM(seg_len_m * CASE WHEN eff_spd <= {calm_max_speed_kmh} THEN w_30 ELSE w_base END) / NULLIF(SUM(seg_len_m), 0.0), {fb_stress}), 3)::DOUBLE AS traffic_stress_index,
        ROUND(COALESCE(SUM(seg_len_m) FILTER (WHERE is_cobble) / NULLIF(SUM(seg_len_m), 0.0), 0.0), 4)::DOUBLE AS cobblestone_ratio,
        ROUND(COALESCE(SUM(seg_len_m * tag_conf) / NULLIF(SUM(seg_len_m), 0.0), {fb_conf_road}), 4)::DOUBLE AS conf_road_attrs
    FROM segs
    GROUP BY h3_res9
),
dead_ends AS ({dead_end_cte_sql}),
canopy AS ({canopy_cte_sql})
SELECT
    r.h3_res9::BIGINT AS h3_res9,
    r.calm_street_ratio::DOUBLE AS calm_street_ratio,
    r.traffic_stress_index::DOUBLE AS traffic_stress_index,
    COALESCE(d.dead_end_node_ratio, 0.0)::DOUBLE AS dead_end_node_ratio,
    r.cobblestone_ratio::DOUBLE AS cobblestone_ratio,
    COALESCE(c.true_canopy_ratio, 0.0)::DOUBLE AS true_canopy_ratio,
    r.conf_road_attrs::DOUBLE AS conf_road_attrs
FROM road_r9 r
LEFT JOIN dead_ends d ON r.h3_res9 = d.h3_res9
LEFT JOIN canopy c ON r.h3_res9 = c.h3_res9
ORDER BY r.h3_res9 ASC;
