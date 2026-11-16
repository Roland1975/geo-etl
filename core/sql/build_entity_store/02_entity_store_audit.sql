-- core/sql/build_entity_store/02_entity_store_audit.sql
-- VERSION ID: 01
-- [REG-GEO-04] & [REG-FLT-GEO-01] Computes Stage 10 H3 indexing & area pruning audit metrics per schema.

INSERT INTO tmp_entity_store_audit
WITH base AS (
    SELECT
        id,
        COALESCE(h3_cell, 0)::BIGINT AS h3_cell,
        {res9_len_expr}::DOUBLE AS r9_cnt,
        {res10_len_expr}::DOUBLE AS r10_cnt
    FROM read_parquet('{pq_str}')
)
SELECT
    '{schema_key}'::VARCHAR AS schema_key,
    '{h3_strategy}'::VARCHAR AS h3_index_strategy,
    GREATEST({input_rows}::BIGINT, COUNT(*)::BIGINT) AS input_rows,
    COUNT(*)::BIGINT AS kept_rows,
    GREATEST(0::BIGINT, {input_rows}::BIGINT - COUNT(*)::BIGINT) AS pruned_rows,
    ROUND(COALESCE(AVG(r9_cnt), 0.0), 2)::DOUBLE AS avg_h3_res9_per_entity,
    ROUND(COALESCE(QUANTILE_CONT(r10_cnt, 0.90), 0.0), 2)::DOUBLE AS p90_h3_res10_per_entity,
    COUNT(*) FILTER (WHERE h3_cell <= 0)::BIGINT AS zero_h3_cell_cnt
FROM base;
