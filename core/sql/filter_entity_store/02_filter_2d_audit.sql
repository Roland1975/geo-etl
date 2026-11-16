-- core/sql/filter_entity_store/02_filter_2d_audit.sql
-- VERSION ID: 01
-- [REG-FLT-SEM-01] & [REG-FLT-DEDUP-01] Computes 2D (dim1 x dim2) cross-matrix and anti-stacking metrics.

INSERT INTO tmp_filter_2d_cross_matrix
WITH base AS (
    SELECT
        id,
        COALESCE(NULLIF(entity_id, ''), id) AS entity_id,
        1 + COALESCE(len(siblings_ids), 0) AS unpacked_cnt,
        COALESCE(NULLIF(TRIM(CAST({dim1_expr} AS VARCHAR)), ''), '<NULL>') AS dim1_val,
        COALESCE(NULLIF(TRIM(CAST({dim2_expr} AS VARCHAR)), ''), '<NULL>') AS dim2_val
    FROM read_parquet('{pq_str}')
),
grouped AS (
    SELECT
        dim1_val,
        dim2_val,
        COUNT(*)::BIGINT AS fragments_cnt,
        COUNT(DISTINCT entity_id)::BIGINT AS distinct_entities,
        COALESCE(SUM(unpacked_cnt), 0)::BIGINT AS unpacked_with_siblings
    FROM base
    GROUP BY 1, 2
),
ranked AS (
    SELECT
        *,
        ROUND(distinct_entities * 100.0 / NULLIF(SUM(distinct_entities) OVER (), 0), 2)::DOUBLE AS pct_entities,
        ROUND(
            SUM(distinct_entities) OVER (
                ORDER BY distinct_entities DESC, dim1_val ASC, dim2_val ASC
                ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
            ) * 100.0 / NULLIF(SUM(distinct_entities) OVER (), 0),
            2
        )::DOUBLE AS cum_pct
    FROM grouped
)
SELECT
    '{schema_key}'::VARCHAR AS schema_key,
    dim1_val,
    dim2_val,
    fragments_cnt,
    distinct_entities,
    unpacked_with_siblings,
    COALESCE(pct_entities, 0.0)::DOUBLE AS pct_entities,
    COALESCE(cum_pct, 0.0)::DOUBLE AS cum_pct
FROM ranked
ORDER BY distinct_entities DESC, dim1_val ASC, dim2_val ASC;
