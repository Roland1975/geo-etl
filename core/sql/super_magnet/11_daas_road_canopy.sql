-- core/sql/super_magnet/11_daas_road_canopy.sql
-- VERSION ID: 01
-- [REG-SUPER-01] Computes Road Stress, Dead-End Node Ratio, Cobblestone Ratio, and True Canopy Ratio.

CREATE OR REPLACE TEMP TABLE tmp_daas_road_canopy_res9 AS
WITH road_r9 AS (
    SELECT h3_res9,
        ROUND(AVG(CASE WHEN road_class IN ('residential', 'living_street', 'pedestrian', 'footway') AND max_speed_kmh <= 30 THEN 1.0 ELSE 0.0 END), 4) AS calm_street_ratio,
        ROUND(LEAST(1.0, AVG((max_speed_kmh / 100.0) * CASE road_class WHEN 'primary' THEN 1.0 WHEN 'trunk' THEN 1.0 WHEN 'secondary' THEN 0.75 WHEN 'tertiary' THEN 0.50 WHEN 'residential' THEN 0.25 ELSE 0.15 END)), 4) AS traffic_stress_index,
        ROUND(AVG(CASE WHEN is_cobblestone_seg THEN 1.0 ELSE 0.0 END), 4) AS cobblestone_ratio,
        ROUND(AVG(CASE WHEN street_fr IS NOT NULL OR street_nl IS NOT NULL THEN 1.0 ELSE 0.7 END), 4) AS conf_road_attrs
    FROM tmp_road_magnets GROUP BY h3_res9
),
dead_ends AS ({dead_end_cte_sql}),
green_water_r9 AS (
    SELECT h3_cell AS h3_res9, SUM(ST_Area(geometry)) AS gw_area_m2
    FROM (
        SELECT h3_cell, geometry FROM {flt_lu_expr} WHERE geometry IS NOT NULL
           AND (CAST(misc.subtype AS VARCHAR) IN ('park', 'recreation', 'garden', 'nature_reserve', 'protected', 'horticulture', 'allotments') OR CAST(misc.class AS VARCHAR) IN ('park', 'recreation', 'garden', 'nature_reserve'))
        UNION ALL SELECT h3_cell, geometry FROM {flt_water_expr} WHERE geometry IS NOT NULL
    ) GROUP BY h3_cell
)
SELECT r.h3_res9, r.calm_street_ratio, r.traffic_stress_index,
    COALESCE(d.dead_end_node_ratio, 0.0)::DOUBLE AS dead_end_node_ratio, r.cobblestone_ratio,
    LEAST(1.0, ROUND(COALESCE(g.gw_area_m2, 0.0) / {h3_res9_avg_area_m2}, 4))::DOUBLE AS true_canopy_ratio, r.conf_road_attrs
FROM road_r9 r LEFT JOIN dead_ends d ON r.h3_res9 = d.h3_res9 LEFT JOIN green_water_r9 g ON r.h3_res9 = g.h3_res9;
