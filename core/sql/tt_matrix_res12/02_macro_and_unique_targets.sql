-- core/sql/tt_matrix_res12/02_macro_and_unique_targets.sql
-- VERSION ID: 01
-- [REG-VAL-05] Extracts unique local proximity targets and macro structural targets.

CREATE OR REPLACE TEMP TABLE tmp_tt_macro_features AS
SELECT * FROM tmp_tt_local_features
WHERE tuple_slug IN (
    'stop_sncb__stop_rail', 'poi_government_office__government_office',
    'poi_government_office__town_hall', 'poi_hospital__hospital', 'lu_medical__hospital'
)
UNION ALL
SELECT
    entity_id, 'HIGHWAY_ACCESS'::VARCHAR AS entity_role,
    CASE target_slug
        WHEN 'road_motorway' THEN 'highway_motorway_onramp'
        WHEN 'road_trunk' THEN 'highway_motorway_axis'
        WHEN 'road_primary' THEN 'highway_primary_road'
        ELSE 'highway_secondary_road'
    END AS tuple_slug,
    target_slug AS label, target_res12, target_res9, lon, lat, x_3812, y_3812
FROM {hw_targets_expr};

CREATE OR REPLACE TEMP TABLE tmp_tt_unique_local_targets AS
WITH capped AS (
    SELECT *, row_number() OVER (PARTITION BY entity_id ORDER BY target_res12 ASC) AS rk,
           COUNT(*) OVER (PARTITION BY entity_id) AS cnt
    FROM tmp_tt_local_features
)
SELECT target_res12, FIRST(target_res9) AS target_res9, FIRST(tuple_slug) AS primary_slug,
    BOOL_OR(tuple_slug IN (
        'lu_park__park', 'poi_food_and_beverage_store__grocery_store',
        'poi_convenience_store__convenience_store', 'poi_pharmacy_and_drug_store__pharmacy',
        'stop_stib__stop_tram', 'stop_stib__stop_bus'
    )) AS is_priority_slug,
    FIRST(lon) AS lon, FIRST(lat) AS lat, FIRST(x_3812) AS x_3812, FIRST(y_3812) AS y_3812
FROM capped WHERE cnt <= 3 OR (rk % GREATEST(1, CAST(FLOOR(cnt / 3.0) AS INTEGER))) = 1 GROUP BY 1;

CREATE OR REPLACE TEMP TABLE tmp_tt_unique_macro_targets AS
WITH dedup AS (
    SELECT * FROM tmp_tt_macro_features
    QUALIFY row_number() OVER (PARTITION BY tuple_slug, entity_id ORDER BY target_res12 ASC) = 1
)
SELECT target_res12, FIRST(tuple_slug) AS tuple_slug, FIRST(lon) AS lon, FIRST(lat) AS lat,
    FIRST(x_3812) AS x_3812, FIRST(y_3812) AS y_3812
FROM dedup GROUP BY 1;
