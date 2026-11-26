-- core/sql/build_division_store/04_division_audit.sql
-- [REG-DL-01] Computes regionalized L1..L5 inventory, reconstructed L5->L1 lineage chains, and blindspot probes.

CREATE OR REPLACE TEMP TABLE tmp_division_audit_regional AS
WITH ranked_samples AS (
    SELECT
        COALESCE(NULLIF(TRIM(region), ''), 'GLOBAL_L1') AS reg_key,
        hierarchy_level,
        subtype,
        COALESCE(name_fr, name, division_id) || ' / ' || COALESCE(name_nl, name, division_id) AS label_pair,
        row_number() OVER (
            PARTITION BY COALESCE(NULLIF(TRIM(region), ''), 'GLOBAL_L1'), hierarchy_level, subtype
            ORDER BY division_id ASC
        ) AS rn
    FROM tmp_reconciled_divisions
),
agg_samples AS (
    SELECT
        reg_key,
        hierarchy_level,
        subtype,
        string_agg(label_pair, ' | ' ORDER BY rn ASC) AS sample_fr_nl
    FROM ranked_samples
    WHERE rn <= 3
    GROUP BY 1, 2, 3
)
SELECT
    COALESCE(NULLIF(TRIM(r.region), ''), 'GLOBAL_L1')::VARCHAR AS region,
    r.hierarchy_level::INTEGER AS hierarchy_level,
    r.subtype::VARCHAR AS subtype,
    COUNT(*)::BIGINT AS total_divs,
    COUNT(*) FILTER (WHERE COALESCE(r.has_area_poly, FALSE))::BIGINT AS with_polygon,
    COUNT(*) FILTER (WHERE NOT COALESCE(r.has_area_poly, FALSE))::BIGINT AS point_buffered,
    ROUND(COALESCE(MIN(ST_Area(r.geometry)) / 1000000.0, 0.0), 4)::DOUBLE AS min_area_km2,
    ROUND(COALESCE(MAX(ST_Area(r.geometry)) / 1000000.0, 0.0), 4)::DOUBLE AS max_area_km2,
    COALESCE(s.sample_fr_nl, '-')::VARCHAR AS sample_fr_nl
FROM tmp_reconciled_divisions r
LEFT JOIN agg_samples s
  ON COALESCE(NULLIF(TRIM(r.region), ''), 'GLOBAL_L1') = s.reg_key
 AND r.hierarchy_level = s.hierarchy_level
 AND r.subtype = s.subtype
GROUP BY 1, 2, 3, s.sample_fr_nl
ORDER BY 1 ASC, 2 ASC, total_divs DESC, 3 ASC;

CREATE OR REPLACE TEMP TABLE tmp_division_audit_chains AS
SELECT
    COALESCE(NULLIF(TRIM(d0.region), ''), 'GLOBAL_L1')::VARCHAR AS region,
    d0.hierarchy_level::INTEGER AS leaf_level,
    d0.subtype::VARCHAR AS leaf_subtype,
    concat_ws(
        ' -> ',
        COALESCE(d0.name_fr, d0.name, d0.division_id) || ' (L' || d0.hierarchy_level || ':' || d0.subtype || ')',
        CASE WHEN p1.division_id IS NOT NULL THEN COALESCE(p1.name_fr, p1.name, p1.division_id) || ' (L' || p1.hierarchy_level || ':' || p1.subtype || ')' END,
        CASE WHEN p2.division_id IS NOT NULL THEN COALESCE(p2.name_fr, p2.name, p2.division_id) || ' (L' || p2.hierarchy_level || ':' || p2.subtype || ')' END,
        CASE WHEN p3.division_id IS NOT NULL THEN COALESCE(p3.name_fr, p3.name, p3.division_id) || ' (L' || p3.hierarchy_level || ':' || p3.subtype || ')' END,
        CASE WHEN p4.division_id IS NOT NULL THEN COALESCE(p4.name_fr, p4.name, p4.division_id) || ' (L' || p4.hierarchy_level || ':' || p4.subtype || ')' END,
        CASE WHEN p5.division_id IS NOT NULL THEN COALESCE(p5.name_fr, p5.name, p5.division_id) || ' (L' || p5.hierarchy_level || ':' || p5.subtype || ')' END,
        CASE WHEN p6.division_id IS NOT NULL THEN COALESCE(p6.name_fr, p6.name, p6.division_id) || ' (L' || p6.hierarchy_level || ':' || p6.subtype || ')' END
    )::VARCHAR AS lineage_chain
FROM tmp_reconciled_divisions d0
LEFT JOIN tmp_reconciled_divisions p1 ON d0.parent_division_id = p1.division_id
LEFT JOIN tmp_reconciled_divisions p2 ON p1.parent_division_id = p2.division_id
LEFT JOIN tmp_reconciled_divisions p3 ON p2.parent_division_id = p3.division_id
LEFT JOIN tmp_reconciled_divisions p4 ON p3.parent_division_id = p4.division_id
LEFT JOIN tmp_reconciled_divisions p5 ON p4.parent_division_id = p5.division_id
LEFT JOIN tmp_reconciled_divisions p6 ON p5.parent_division_id = p6.division_id
ORDER BY d0.hierarchy_level DESC, d0.has_area_poly DESC, d0.division_id ASC
LIMIT 15;
