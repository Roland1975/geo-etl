-- core/sql/topology_face_to_face/02_occlusion_and_facing_store.sql
-- VERSION ID: 02
-- [REG-GEO-02] Resolves 1-N occlusion and orders facing_segments by road class priority and distance_pass.

CREATE TABLE {out_table_b} AS
WITH filtered_matches AS (
    SELECT
        m.building_id, m.segment_id,
        FIRST(m.class) AS class,
        FIRST(rb.street_fr) AS street_fr,
        FIRST(rb.street_nl) AS street_nl,
        FIRST(m.ray_h3_res14) AS anchor_h3_res14,
        m.best_pass AS distance_pass,
        ROUND(MIN(ST_Distance(m.bld_geom, rb.geometry)), 1)::DOUBLE AS distance_m
    FROM v_topo_raw_matches m
    LEFT JOIN tmp_roads_base rb ON m.segment_id = rb.segment_id
    WHERE m.pass_level = m.best_pass
    GROUP BY m.building_id, m.segment_id, m.best_pass
)
SELECT
    building_id,
    list(
        {{
            'segment_id': segment_id, 'class': class,
            'street_fr': street_fr, 'street_nl': street_nl,
            'distance_pass': distance_pass,
            'distance_m': COALESCE(distance_m, 0.0)::DOUBLE,
            'anchor_h3_res14': anchor_h3_res14
        }}
        ORDER BY
            CASE WHEN class IN ('service', 'footway') THEN 1 ELSE 0 END ASC,
            distance_pass ASC,
            CASE class
                WHEN 'primary' THEN 1 WHEN 'trunk' THEN 2 WHEN 'secondary' THEN 3
                WHEN 'tertiary' THEN 4 WHEN 'residential' THEN 5 WHEN 'living_street' THEN 6
                WHEN 'pedestrian' THEN 7 WHEN 'unclassified' THEN 8 WHEN 'service' THEN 9
                ELSE 10
            END ASC,
            distance_m ASC, segment_id ASC
    ) AS facing_segments
FROM filtered_matches
GROUP BY building_id;