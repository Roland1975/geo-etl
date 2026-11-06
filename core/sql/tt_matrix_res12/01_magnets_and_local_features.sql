-- core/sql/tt_matrix_res12/01_magnets_and_local_features.sql
-- VERSION ID: 01
-- [REG-VAL-05] & [GLOBAL-ARC-10] Prepares H3 Res 12 road magnets and local proximity features.

CREATE OR REPLACE TEMP TABLE tmp_tt_road_magnets AS
SELECT
    m.h3_res12::BIGINT AS h3_res12, m.h3_res11::BIGINT AS h3_res11,
    m.h3_res9::BIGINT AS h3_res9, m.h3_res8::BIGINT AS h3_res8,
    m.iso_origin_res9::BIGINT AS iso_origin_res9, m.iso_origin_res8::BIGINT AS iso_origin_res8,
    m.segment_id::VARCHAR AS segment_id, m.road_class::VARCHAR AS road_class,
    m.street_fr::VARCHAR AS street_fr,
    m.dist_motorway_track_m::DOUBLE AS dist_motorway_track_m,
    m.dist_primary_track_m::DOUBLE AS dist_primary_track_m,
    ST_X(ST_Centroid(m.geometry))::DOUBLE AS x_3812,
    ST_Y(ST_Centroid(m.geometry))::DOUBLE AS y_3812,
    ST_X(ST_Transform(ST_Centroid(m.geometry), 'EPSG:3812', 'OGC:CRS84', true))::DOUBLE AS lon,
    ST_Y(ST_Transform(ST_Centroid(m.geometry), 'EPSG:3812', 'OGC:CRS84', true))::DOUBLE AS lat
FROM {magnet_index_expr} m
WHERE m.h3_res12 IS NOT NULL AND m.h3_res12 > 0;

CREATE OR REPLACE TEMP TABLE tmp_tt_local_features AS
WITH expanded_mags AS (
    SELECT
        entity_id, entity_role, tuple_slug,
        COALESCE(name_fr, name_nl, tuple_slug) AS label,
        unnest(CASE WHEN magnet_ids IS NOT NULL AND len(magnet_ids) > 0 THEN magnet_ids
                    WHEN magnet_id IS NOT NULL THEN [magnet_id] ELSE []::VARCHAR[] END) AS ref_magnet_id
    FROM {magnet_features_expr}
    WHERE entity_role IN ('LAND_USE', 'POI', 'TRANSIT_STOP')
      AND COALESCE(primary_cat, '') != 'green_space'
)
SELECT DISTINCT
    e.entity_id, e.entity_role, e.tuple_slug, e.label,
    m.h3_res12 AS target_res12, m.h3_res9 AS target_res9,
    m.lon, m.lat, m.x_3812, m.y_3812
FROM expanded_mags e
JOIN tmp_tt_road_magnets m ON ('0x' || e.ref_magnet_id)::BIGINT = m.h3_res12
WHERE m.h3_res12 > 0;
