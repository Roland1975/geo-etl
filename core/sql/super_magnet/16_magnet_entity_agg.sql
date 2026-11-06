-- core/sql/super_magnet/16_magnet_entity_agg.sql
-- VERSION ID: 01
-- [REG-SUPER-01] Aggregates 1-M linked entities per H3 Res 12 magnet for super_magnet_index.

CREATE OR REPLACE TEMP TABLE tmp_magnet_entity_agg AS
WITH bld_agg AS (
    SELECT h3_res12, COUNT(DISTINCT entity_id)::SMALLINT AS n_buildings
    FROM tmp_bld_magnet_links WHERE h3_res12 IS NOT NULL GROUP BY h3_res12
),
addr_agg AS (
    SELECT h3_res12,
        FIRST(postcode ORDER BY postcode ASC) FILTER (WHERE postcode IS NOT NULL) AS postcode,
        list_sort(list_distinct(list(house_number) FILTER (WHERE house_number IS NOT NULL AND house_number != ''))) AS house_numbers,
        COUNT(DISTINCT house_number) FILTER (WHERE house_number IS NOT NULL AND house_number != '')::SMALLINT AS n_house_numbers,
        COUNT(*) FILTER (WHERE unit IS NOT NULL AND unit != '')::SMALLINT AS n_bosa_units,
        COUNT(*)::SMALLINT AS n_addresses
    FROM tmp_addr_magnet_links WHERE h3_res12 IS NOT NULL GROUP BY h3_res12
),
poi_agg AS (
    SELECT h3_res12, COUNT(DISTINCT entity_id)::SMALLINT AS n_pois
    FROM tmp_poi_magnet_links WHERE h3_res12 IS NOT NULL GROUP BY h3_res12
),
lu_agg AS (
    SELECT m.h3_res12, COUNT(DISTINCT u.entity_id)::SMALLINT AS n_land_uses
    FROM (SELECT entity_id, unnest(magnet_ids) AS mag_id FROM tmp_lu_magnet_links) u
    JOIN tmp_road_magnets m ON u.mag_id = m.magnet_id GROUP BY m.h3_res12
),
stop_agg AS (
    SELECT h3_res12, COUNT(DISTINCT entity_id)::SMALLINT AS n_stops
    FROM tmp_stop_magnet_links WHERE h3_res12 IS NOT NULL GROUP BY h3_res12
)
SELECT
    m.h3_res12, a.postcode, COALESCE(a.house_numbers, []::VARCHAR[]) AS house_numbers,
    COALESCE(b.n_buildings, 0)::SMALLINT AS n_buildings,
    COALESCE(a.n_house_numbers, 0)::SMALLINT AS n_house_numbers,
    COALESCE(a.n_bosa_units, 0)::SMALLINT AS n_bosa_units,
    COALESCE(a.n_addresses, 0)::SMALLINT AS n_addresses,
    COALESCE(p.n_pois, 0)::SMALLINT AS n_pois,
    COALESCE(l.n_land_uses, 0)::SMALLINT AS n_land_uses,
    COALESCE(s.n_stops, 0)::SMALLINT AS n_stops
FROM (SELECT DISTINCT h3_res12 FROM tmp_road_magnets) m
LEFT JOIN bld_agg b ON m.h3_res12 = b.h3_res12
LEFT JOIN addr_agg a ON m.h3_res12 = a.h3_res12
LEFT JOIN poi_agg p ON m.h3_res12 = p.h3_res12
LEFT JOIN lu_agg l ON m.h3_res12 = l.h3_res12
LEFT JOIN stop_agg s ON m.h3_res12 = s.h3_res12;
