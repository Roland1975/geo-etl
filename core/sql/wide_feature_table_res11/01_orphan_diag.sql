-- core/sql/wide_feature_table_res11/01_orphan_diag.sql
-- VERSION ID: 01
-- [REG-WIDE-01] & [REG-SUPER-01] Evaluates Res 11 presence for orphan addresses/POIs and fused SuperPOIs.

INSERT INTO tmp_res11_orphan_diag
WITH super_flags AS (
    SELECT
        entity_id::VARCHAR AS entity_id,
        unnest(h3_res10)::BIGINT AS h3_res10,
        (entity_role = 'ADDRESS' AND match_pass = 'PASS_4_ORPHAN') AS is_orphan_addr,
        (entity_role IN ('POI', 'TRANSIT_STOP') AND match_pass = 'PASS_4_ORPHAN') AS is_orphan_poi,
        COALESCE(is_h3_fused, FALSE) AS is_fused
    FROM {super_atomic_expr}
    WHERE h3_res10 IS NOT NULL
      AND (match_pass = 'PASS_4_ORPHAN' OR COALESCE(is_h3_fused, FALSE) = TRUE)
),
pt_frags AS ({pt_sql})
SELECT
    c.h3_res11,
    COALESCE(BOOL_OR(sf.is_orphan_addr), FALSE) AS has_orphan_address,
    COALESCE(BOOL_OR(sf.is_orphan_poi), FALSE) AS has_orphan_poi,
    COALESCE(BOOL_OR(sf.is_fused), FALSE) AS has_fused_superpoi
FROM super_flags sf
JOIN tmp_target_res11 c ON sf.h3_res10 = c.h3_res10
LEFT JOIN pt_frags p ON sf.entity_id = p.entity_id AND sf.h3_res10 = p.h3_res10
WHERE sf.is_fused = TRUE
   OR p.entity_id IS NULL
   OR (
       p.xmax >= c.xmin AND p.xmin <= c.xmax
       AND p.ymax >= c.ymin AND p.ymin <= c.ymax
       AND ST_Intersects(p.geometry, c.cell11_geom)
   )
GROUP BY c.h3_res11;