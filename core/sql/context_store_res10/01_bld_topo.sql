-- core/sql/context_store_res10/01_bld_topo.sql
-- VERSION ID: 01
-- [REG-WIDE-01] & [REG-SUPER-01] Aggregates H3 Res 10 building subtypes and inherited road/transit topology.

CREATE OR REPLACE TEMP TABLE tmp_res10_bld_topo AS
WITH bld_raw AS (
    SELECT
        unnest(h3_res10)::BIGINT AS h3_res10,
        {b_id}::VARCHAR AS building_id,
        NULLIF(TRIM(CAST(misc.subtype AS VARCHAR)), '') AS raw_sub
    FROM {b_tbl}
    WHERE h3_res10 IS NOT NULL
),
bld_unnested AS (
    SELECT
        r.h3_res10,
        r.building_id,
        COALESCE(r.raw_sub, NULLIF(NULLIF(sb.imputed_cat, '<NULL>'), 'unclassified'), '') AS subtype,
        sb.topo_match_status
    FROM bld_raw r
    LEFT JOIN tmp_super_bld_cat sb ON r.building_id = sb.building_id
)
SELECT
    b.h3_res10,
    TRUE AS any_bld,
    {bld_agg_sql},
    {topo_agg_sql},
    COALESCE(
        BOOL_OR(
            b.subtype IN ({known_in})
            AND COALESCE(b.topo_match_status = 'ISOLATED_UNMATCHED', t.building_id IS NULL)
        ),
        FALSE
    ) AS is_isolated_habited_bld
FROM bld_unnested b
LEFT JOIN tmp_bld_topo_lookup t ON b.building_id = t.building_id
GROUP BY b.h3_res10;