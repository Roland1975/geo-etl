-- core/sql/wide_feature_table_res11/02_bld_topo.sql
-- VERSION ID: 01
-- [REG-WIDE-01] & [REG-SUPER-01] Clips buildings to H3 Res 11 and propagates parent building topology.

CREATE OR REPLACE TEMP TABLE tmp_res11_bld_topo AS
WITH bld_res10 AS (
    SELECT
        unnest(h3_res10)::BIGINT AS h3_res10,
        {b_id}::VARCHAR AS building_id,
        NULLIF(TRIM(CAST(misc.subtype AS VARCHAR)), '') AS raw_sub,
        geometry,
        ST_XMin(geometry) AS b_xmin, ST_XMax(geometry) AS b_xmax,
        ST_YMin(geometry) AS b_ymin, ST_YMax(geometry) AS b_ymax
    FROM {b_tbl}
    WHERE geometry IS NOT NULL AND h3_res10 IS NOT NULL
),
clipped_bld_res11 AS (
    SELECT
        c.h3_res11,
        b.building_id,
        COALESCE(b.raw_sub, NULLIF(NULLIF(sb.imputed_cat, '<NULL>'), 'unclassified'), '') AS subtype,
        sb.topo_match_status
    FROM bld_res10 b
    LEFT JOIN tmp_super_bld_cat_11 sb ON b.building_id = sb.building_id
    JOIN tmp_target_res11 c ON b.h3_res10 = c.h3_res10
    WHERE b.b_xmax >= c.xmin AND b.b_xmin <= c.xmax
      AND b.b_ymax >= c.ymin AND b.b_ymin <= c.ymax
      AND ST_IsEmpty(ST_Intersection(b.geometry, c.cell11_geom)) = FALSE
)
SELECT
    b.h3_res11,
    {bld_agg_sql},
    {topo_agg_sql},
    COALESCE(
        BOOL_OR(
            b.subtype IN ({known_in})
            AND COALESCE(b.topo_match_status = 'ISOLATED_UNMATCHED', t.building_id IS NULL)
        ),
        FALSE
    ) AS is_isolated_habited_bld
FROM clipped_bld_res11 b
LEFT JOIN tmp_bld_topo_lookup_11 t ON b.building_id = t.building_id
GROUP BY b.h3_res11;