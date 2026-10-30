-- core/sql/build_context_store_res10_bld_diag.sql
-- VERSION ID: 01
-- [REG-WIDE-01] & [REG-SUPER-01] Aggregates H3 Res 10 orphan/diagnostic flags from super_entities_atomic.

INSERT INTO tmp_res10_super_diag
WITH unnested_super AS (
    SELECT
        unnest(h3_res10)::BIGINT AS h3_res10,
        entity_role,
        COALESCE(primary_cat, '') AS primary_cat,
        COALESCE(match_pass, '') AS match_pass,
        best_pass,
        COALESCE(is_h3_fused, FALSE) AS is_h3_fused
    FROM {super_atomic_expr}
    WHERE h3_res10 IS NOT NULL
)
SELECT
    h3_res10,
    (
        COALESCE(BOOL_OR(entity_role = 'ADDRESS' AND match_pass = 'PASS_4_ORPHAN'), FALSE)
        OR COALESCE(BOOL_OR(entity_role IN ('POI', 'TRANSIT_STOP') AND match_pass = 'PASS_4_ORPHAN'), FALSE)
        OR COALESCE(
            BOOL_OR(
                entity_role = 'BUILDING'
                AND primary_cat NOT IN ('<NULL>', 'unclassified', '')
                AND best_pass IS NULL
            ),
            FALSE
        )
        OR COALESCE(BOOL_OR(is_h3_fused), FALSE)
    ) AS any_diag,
    COALESCE(BOOL_OR(entity_role = 'ADDRESS' AND match_pass = 'PASS_4_ORPHAN'), FALSE) AS has_orphan_address,
    COALESCE(BOOL_OR(entity_role IN ('POI', 'TRANSIT_STOP') AND match_pass = 'PASS_4_ORPHAN'), FALSE) AS has_orphan_poi,
    COALESCE(
        BOOL_OR(
            entity_role = 'BUILDING'
            AND primary_cat NOT IN ('<NULL>', 'unclassified', '')
            AND best_pass IS NULL
        ),
        FALSE
    ) AS is_isolated_habited_bld,
    COALESCE(BOOL_OR(is_h3_fused), FALSE) AS has_fused_superpoi
FROM unnested_super
WHERE h3_res10 IS NOT NULL AND h3_res10 > 0
GROUP BY h3_res10;