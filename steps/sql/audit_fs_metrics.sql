-- steps/sql/audit_fs_metrics.sql
-- VERSION ID: 04
SELECT 
    COUNT(entity_id) FILTER (WHERE theme = 'places') AS t_p,
    APPROX_COUNT_DISTINCT(entity_id) FILTER (WHERE theme = 'places') AS u_p,
    COUNT(entity_id) FILTER (WHERE theme = 'buildings' AND type = 'building_part') AS t_b,
    APPROX_COUNT_DISTINCT(entity_id) FILTER (WHERE theme = 'buildings' AND type = 'building_part') AS u_b,
    COUNT(entity_id) FILTER (WHERE theme = 'transportation' AND type = 'segment') AS t_s,
    APPROX_COUNT_DISTINCT(entity_id) FILTER (WHERE theme = 'transportation' AND type = 'segment') AS u_s,
    COUNT(entity_id) FILTER (WHERE theme = 'transportation' AND type = 'connector') AS t_c,
    APPROX_COUNT_DISTINCT(entity_id) FILTER (WHERE theme = 'transportation' AND type = 'connector') AS u_c,
    COUNT(entity_id) FILTER (WHERE theme = 'base' AND type = 'infrastructure') AS t_i,
    APPROX_COUNT_DISTINCT(entity_id) FILTER (WHERE theme = 'base' AND type = 'infrastructure') AS u_i,
    COUNT(entity_id) FILTER (WHERE theme = 'base' AND type = 'water') AS t_w,
    APPROX_COUNT_DISTINCT(entity_id) FILTER (WHERE theme = 'base' AND type = 'water') AS u_w,
    COUNT(entity_id) FILTER (WHERE theme = 'transit' AND type = 'stop') AS t_ts,
    APPROX_COUNT_DISTINCT(entity_id) FILTER (WHERE theme = 'transit' AND type = 'stop') AS u_ts,
    COUNT(entity_id) FILTER (WHERE theme = 'transit' AND type = 'route') AS t_tr,
    APPROX_COUNT_DISTINCT(entity_id) FILTER (WHERE theme = 'transit' AND type = 'route') AS u_tr
FROM read_parquet('{str_path}');