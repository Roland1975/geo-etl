-- core/sql/ingest_overture_transit/02_ingest_audit_probes.sql
-- VERSION ID: 01
-- [REG-DL-01] & [GLOBAL-ARC-10] Computes Parquet-first summary metrics and Top-5 (dim1 x dim2) distributions per schema.

INSERT INTO tmp_ingest_audit_summary
WITH base AS (
    SELECT
        id,
        h3_cell,
        has_name,
        UPPER(REPLACE(REPLACE(CAST(ST_GeometryType(geometry) AS VARCHAR), ' Z', ''), ' M', '')) AS gtype,
        COALESCE(NULLIF(TRIM(CAST({dim1_expr} AS VARCHAR)), ''), '<NULL>') AS d1,
        COALESCE(NULLIF(TRIM(CAST({dim2_expr} AS VARCHAR)), ''), '<NULL>') AS d2
    FROM read_parquet('{pq_str}')
),
top_pairs AS (
    SELECT d1, d2, COUNT(*)::BIGINT AS cnt
    FROM base
    GROUP BY 1, 2
    ORDER BY cnt DESC, d1 ASC, d2 ASC
    LIMIT 5
),
agg_stats AS (
    SELECT
        COUNT(*)::BIGINT AS total_rows,
        COUNT(DISTINCT id)::BIGINT AS distinct_ids,
        COUNT(DISTINCT h3_cell) FILTER (WHERE h3_cell > 0)::BIGINT AS distinct_h3_res9,
        COALESCE(string_agg(DISTINCT gtype, ',' ORDER BY gtype), 'EMPTY') AS geom_types_found,
        ROUND(COALESCE(COUNT(*) FILTER (WHERE NOT COALESCE(has_name, FALSE)) * 100.0 / NULLIF(COUNT(*), 0), 0.0), 2) AS null_name_pct,
        COALESCE(BOOL_OR(gtype NOT LIKE 'MULTI%'), FALSE) AS has_non_multi
    FROM base
)
SELECT
    '{schema_key}'::VARCHAR AS schema_key,
    '{source_kind}'::VARCHAR AS source_kind,
    '{cardinality}'::VARCHAR AS cardinality,
    a.total_rows,
    a.distinct_ids,
    a.distinct_h3_res9,
    a.geom_types_found,
    a.null_name_pct,
    COALESCE((SELECT string_agg(d1 || ' / ' || d2 || ' (' || cnt || ')', ' | ') FROM top_pairs), 'EMPTY') AS top_dim1_dim2_sample,
    '{hygiene_rule}'::VARCHAR AS hygiene_rule_applied,
    CASE WHEN a.total_rows > 0 AND a.has_non_multi THEN 'WARN_NON_MULTI' ELSE 'OK' END AS anomaly_status
FROM agg_stats a;

INSERT INTO tmp_ingest_top5_pairs
SELECT
    '{schema_key}'::VARCHAR AS schema_key,
    COALESCE(NULLIF(TRIM(CAST({dim1_expr} AS VARCHAR)), ''), '<NULL>') AS dim1_val,
    COALESCE(NULLIF(TRIM(CAST({dim2_expr} AS VARCHAR)), ''), '<NULL>') AS dim2_val,
    COUNT(*)::BIGINT AS row_cnt
FROM read_parquet('{pq_str}')
GROUP BY 2, 3
ORDER BY row_cnt DESC, dim1_val ASC, dim2_val ASC
LIMIT 5;
