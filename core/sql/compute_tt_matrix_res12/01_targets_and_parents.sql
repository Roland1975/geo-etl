-- core/sql/compute_tt_matrix_res12/01_targets_and_parents.sql
-- VERSION ID: 03
-- [REG-VAL-05] & [GLOBAL-ARC-10] Prepares H3 Res 12 road magnets, h3_res8 local targets, and K=8 macro structural targets.

CREATE OR REPLACE TEMP TABLE tmp_tt_road_magnets AS
SELECT
    m.h3_res12::BIGINT AS h3_res12, m.h3_res11::BIGINT AS h3_res11,
    m.h3_res9::BIGINT AS h3_res9, m.h3_res8::BIGINT AS h3_res8,
    m.anchor_res11_h3_res12::BIGINT AS anchor_res11_h3_res12,
    m.anchor_res9_h3_res12::BIGINT AS anchor_res9_h3_res12,
    m.segment_id::VARCHAR AS segment_id, m.road_class::VARCHAR AS road_class,
    m.street_fr::VARCHAR AS street_fr,
    m.dist_motorway_track_m::DOUBLE AS dist_motorway_track_m,
    m.dist_primary_track_m::DOUBLE AS dist_primary_track_m,
    COALESCE(m.dist_rail_track_m, 2000.0)::DOUBLE AS dist_rail_track_m,
    COALESCE(m.dist_tram_track_m, 1500.0)::DOUBLE AS dist_tram_track_m,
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
      AND COALESCE(primary_cat, '') != 'green_space_unnamed'
)
SELECT DISTINCT
    e.entity_id, e.entity_role, e.tuple_slug, e.label,
    m.h3_res12 AS target_res12, m.h3_res9 AS target_res9, m.h3_res8 AS target_res8,
    m.lon, m.lat, m.x_3812, m.y_3812
FROM expanded_mags e
JOIN tmp_tt_road_magnets m ON ('0x' || e.ref_magnet_id)::BIGINT = m.h3_res12
WHERE m.h3_res12 > 0;
CREATE OR REPLACE TEMP TABLE tmp_tt_macro_features AS
SELECT entity_id, entity_role, tuple_slug, label, target_res12, target_res9, target_res8, lon, lat, x_3812, y_3812,
    CASE WHEN tuple_slug LIKE 'stop_%__stop_rail' THEN 'sncb_rail'
         WHEN tuple_slug IN ('poi_government_office__town_hall', 'poi_government_office__government_office') THEN 'town_hall'
         ELSE 'hospital' END AS macro_cat
FROM tmp_tt_local_features
WHERE tuple_slug IN (
    'stop_sncb__stop_rail', 'poi_government_office__government_office',
    'poi_government_office__town_hall', 'poi_hospital__hospital', 'lu_medical__hospital'
)
UNION ALL
SELECT
    entity_id, 'HIGHWAY_ACCESS'::VARCHAR AS entity_role,
    target_slug AS tuple_slug, target_slug AS label,
    target_res12, target_res9, h3_to_parent_macro(target_res9, 8)::BIGINT AS target_res8, lon, lat, x_3812, y_3812,
    CASE WHEN target_slug IN ('highway_motorway_onramp', 'highway_motorway_axis') THEN 'motorway_onramp'
         WHEN target_slug = 'highway_primary_road' THEN 'primary_road' ELSE 'secondary_road' END AS macro_cat
FROM {hw_targets_expr}
WHERE target_slug IN ('highway_motorway_onramp', 'highway_motorway_axis', 'highway_primary_road', 'highway_secondary_road');
CREATE OR REPLACE TEMP TABLE tmp_tt_unique_local_targets AS
WITH capped AS (
    SELECT *, row_number() OVER (PARTITION BY entity_id ORDER BY target_res12 ASC) AS rk,
           COUNT(*) OVER (PARTITION BY entity_id) AS cnt
    FROM tmp_tt_local_features
)
SELECT target_res12, FIRST(target_res9) AS target_res9, FIRST(target_res8) AS target_res8, FIRST(tuple_slug) AS primary_slug,
    BOOL_OR(
        tuple_slug IN (
            'lu_park__park', 'poi_food_and_beverage_store__grocery_store',
            'poi_convenience_store__convenience_store', 'poi_pharmacy_and_drug_store__pharmacy',
            'stop_sncb__stop_rail'
        )
        OR tuple_slug LIKE 'stop_%__stop_tram'
        OR tuple_slug LIKE 'stop_%__stop_bus'
    ) AS is_priority_slug,
    FIRST(lon) AS lon, FIRST(lat) AS lat, FIRST(x_3812) AS x_3812, FIRST(y_3812) AS y_3812
FROM capped WHERE cnt <= 3 OR (rk % GREATEST(1, CAST(FLOOR(cnt / 3.0) AS INTEGER))) = 1 GROUP BY 1;
CREATE OR REPLACE TEMP TABLE tmp_tt_unique_macro_targets AS
WITH dedup AS (
    SELECT * FROM tmp_tt_macro_features
    QUALIFY row_number() OVER (PARTITION BY tuple_slug, entity_id ORDER BY target_res12 ASC) = 1
)
SELECT target_res12, FIRST(macro_cat) AS macro_cat, FIRST(tuple_slug) AS tuple_slug,
    FIRST(lon) AS lon, FIRST(lat) AS lat, FIRST(x_3812) AS x_3812, FIRST(y_3812) AS y_3812
FROM dedup GROUP BY 1;
