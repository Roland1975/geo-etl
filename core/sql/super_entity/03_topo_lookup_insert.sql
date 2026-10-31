-- core/sql/super_entity/03_topo_lookup_insert.sql
-- VERSION ID: 02
-- [REG-SUPER-01] & [REG-GEO-02] Populates tmp_topo_lookup and tmp_road_has_bld with transit co-presence.

INSERT INTO tmp_topo_lookup
WITH road_names AS ({road_name_cte}),
road_cells AS ({road_cell_cte}),
qualified_segments AS (
    SELECT rc.segment_id, COALESCE(BOOL_OR(t.t_mode = 'tram'), FALSE) AS seg_has_tram, COALESCE(BOOL_OR(t.t_mode = 'bus'), FALSE) AS seg_has_bus
    FROM road_cells rc LEFT JOIN ({t_cte}) t ON rc.h3_co = t.h3_co GROUP BY rc.segment_id
),
un_topo AS (
    SELECT regexp_replace(building_id::VARCHAR, '_[0-9a-f]{{15}}_[0-9]+$', '') AS building_id, unnest(facing_segments) AS seg
    FROM {topo_store_expr} WHERE facing_segments IS NOT NULL AND len(facing_segments) > 0
)
SELECT
    u.building_id,
    FIRST(u.seg.distance_pass ORDER BY {seg_order})::INTEGER,
    FIRST(regexp_replace(u.seg.segment_id::VARCHAR, '_[0-9a-f]{{15}}_[0-9]+$', '') ORDER BY {seg_order}),
    list_distinct(list(regexp_replace(u.seg.segment_id::VARCHAR, '_[0-9a-f]{{15}}_[0-9]+$', '') ORDER BY {seg_order})),
    list(STRUCT_PACK(segment_id := regexp_replace(u.seg.segment_id::VARCHAR, '_[0-9a-f]{{15}}_[0-9]+$', ''), class := COALESCE(u.seg.class, ''), distance_pass := u.seg.distance_pass::INTEGER, r_fr := COALESCE(r.r_fr, ''), r_nl := COALESCE(r.r_nl, '')) ORDER BY {seg_order}),
    list_distinct(list_filter(list(r.r_fr), lambda x: x IS NOT NULL AND x != '')),
    list_distinct(list_filter(list(r.r_nl), lambda x: x IS NOT NULL AND x != '')),
    STRUCT_PACK(
        is_face_to_primary := COALESCE(BOOL_OR(u.seg.class = 'primary'), FALSE),
        is_face_to_secondary := COALESCE(BOOL_OR(u.seg.class = 'secondary'), FALSE),
        is_face_to_tertiary := COALESCE(BOOL_OR(u.seg.class = 'tertiary'), FALSE),
        is_face_to_residential := COALESCE(BOOL_OR(u.seg.class = 'residential'), FALSE),
        is_facing_road_with_tram := COALESCE(BOOL_OR(COALESCE(q.seg_has_tram, FALSE)), FALSE),
        is_facing_road_with_bus := COALESCE(BOOL_OR(COALESCE(q.seg_has_bus, FALSE)), FALSE),
        has_pass_1 := COALESCE(BOOL_OR(u.seg.distance_pass = 1), FALSE),
        has_pass_2 := COALESCE(BOOL_OR(u.seg.distance_pass = 2), FALSE),
        has_pass_3 := COALESCE(BOOL_OR(u.seg.distance_pass = 3), FALSE),
        has_pass_4 := COALESCE(BOOL_OR(u.seg.distance_pass = 4), FALSE)
    )
FROM un_topo u
LEFT JOIN road_names r ON regexp_replace(u.seg.segment_id::VARCHAR, '_[0-9a-f]{{15}}_[0-9]+$', '') = r.segment_id
LEFT JOIN qualified_segments q ON regexp_replace(u.seg.segment_id::VARCHAR, '_[0-9a-f]{{15}}_[0-9]+$', '') = q.segment_id
GROUP BY u.building_id;

INSERT INTO tmp_road_has_bld
SELECT DISTINCT unnest(facing_segment_ids) FROM tmp_topo_lookup
WHERE facing_segment_ids IS NOT NULL AND len(facing_segment_ids) > 0;