-- core/sql/wide_context/02_building_topo_from_raw.sql
-- VERSION ID: 02
-- [REG-WIDE-01] & [REG-GEO-02] Fallback building topology lookup from raw face_to_face_store and transit co-presence.

INSERT INTO {out_temp_table}
WITH road_cells AS ({road_cte}),
qualified_segments AS (
    SELECT
        r.segment_id,
        COALESCE(BOOL_OR(t.t_mode = 'tram'), FALSE) AS seg_has_tram,
        COALESCE(BOOL_OR(t.t_mode = 'bus'), FALSE) AS seg_has_bus
    FROM road_cells r
    LEFT JOIN ({t_cte}) t ON r.h3_co = t.h3_co
    GROUP BY r.segment_id
),
unnested_topo AS (
    SELECT
        regexp_replace(building_id::VARCHAR, '_[0-9a-f]{{15}}_[0-9]+$', '') AS building_id,
        unnest(facing_segments) AS seg
    FROM {topo_store_expr}
    WHERE facing_segments IS NOT NULL AND len(facing_segments) > 0
)
SELECT
    u.building_id,
    COALESCE(BOOL_OR(u.seg.class = 'primary'), FALSE),
    COALESCE(BOOL_OR(u.seg.class = 'secondary'), FALSE),
    COALESCE(BOOL_OR(u.seg.class = 'tertiary'), FALSE),
    COALESCE(BOOL_OR(u.seg.class = 'residential'), FALSE),
    COALESCE(BOOL_OR(COALESCE(q.seg_has_tram, FALSE)), FALSE),
    COALESCE(BOOL_OR(COALESCE(q.seg_has_bus, FALSE)), FALSE),
    COALESCE(BOOL_OR(u.seg.distance_pass = 1), FALSE),
    COALESCE(BOOL_OR(u.seg.distance_pass = 2), FALSE),
    COALESCE(BOOL_OR(u.seg.distance_pass = 3), FALSE),
    COALESCE(BOOL_OR(u.seg.distance_pass = 4), FALSE)
FROM unnested_topo u
LEFT JOIN qualified_segments q
  ON regexp_replace(u.seg.segment_id::VARCHAR, '_[0-9a-f]{{15}}_[0-9]+$', '') = q.segment_id
GROUP BY u.building_id;