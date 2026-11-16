-- core/sql/build_entity_clipped_store/02_clipped_audit.sql
-- VERSION ID: 01
-- [REG-GEO-04] & [GLOBAL-ARC-22] Computes Stage 11 physical H3 clipping fragmentation metrics per schema.

INSERT INTO tmp_clipped_fragmentation_audit
WITH ent_counts AS (
    SELECT
        entity_id,
        COUNT(*)::BIGINT AS frag_cnt
    FROM read_parquet('{pq_str}')
    GROUP BY entity_id
)
SELECT
    '{schema_key}'::VARCHAR AS schema_key,
    COUNT(*)::BIGINT AS distinct_master_entities,
    COALESCE(SUM(frag_cnt), 0)::BIGINT AS total_clipped_fragments,
    ROUND(COALESCE(SUM(frag_cnt)::DOUBLE / NULLIF(COUNT(*), 0), 0.0), 2)::DOUBLE AS fragmentation_ratio,
    ROUND(COALESCE(COUNT(*) FILTER (WHERE frag_cnt = 1) * 100.0 / NULLIF(COUNT(*), 0), 0.0), 2)::DOUBLE AS single_cell_bypass_pct,
    ROUND(COALESCE(COUNT(*) FILTER (WHERE frag_cnt > 1) * 100.0 / NULLIF(COUNT(*), 0), 0.0), 2)::DOUBLE AS multi_cell_intersected_pct,
    COALESCE(MAX(frag_cnt), 0)::BIGINT AS max_fragments_per_entity
FROM ent_counts;

INSERT INTO tmp_clipped_top5_entities
SELECT
    '{schema_key}'::VARCHAR AS schema_key,
    entity_id::VARCHAR AS entity_id,
    COUNT(*)::BIGINT AS fragments_cnt,
    COUNT(DISTINCT h3_cell)::BIGINT AS distinct_h3_cells
FROM read_parquet('{pq_str}')
GROUP BY entity_id
ORDER BY fragments_cnt DESC, entity_id ASC
LIMIT 5;
