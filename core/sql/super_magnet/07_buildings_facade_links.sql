-- core/sql/super_magnet/07_buildings_facade_links.sql
-- VERSION ID: 01
-- [REG-SUPER-01] Selects 1-M active facade magnets (<= 25m) or 1:1 fallback (<= 50m) per building.

CREATE OR REPLACE TEMP TABLE tmp_bld_magnet_links AS
WITH ranked AS (
    SELECT *, MIN(dist_facade_m) OVER (PARTITION BY entity_id) AS min_facade_m
    FROM tmp_bld_magnet_dists
)
SELECT entity_id, magnet_id, segment_id, h3_res12, h3_res11, h3_res9,
    street_fr, street_nl, street_norm_fr, street_norm_nl, dist_centroid_m, dist_facade_m
FROM ranked
WHERE dist_facade_m <= {bld_active_facade_max_dist_m}
   OR (min_facade_m > {bld_active_facade_max_dist_m} AND dist_facade_m = min_facade_m);

CREATE OR REPLACE TEMP TABLE tmp_bld_links_agg AS
SELECT entity_id,
    FIRST(segment_id ORDER BY dist_facade_m ASC) AS segment_id,
    FIRST(magnet_id ORDER BY dist_facade_m ASC) AS magnet_id,
    list_distinct(list(magnet_id ORDER BY dist_facade_m ASC)) AS magnet_ids,
    FIRST(h3_res12 ORDER BY dist_facade_m ASC) AS h3_res12,
    FIRST(h3_res11 ORDER BY dist_facade_m ASC) AS h3_res11,
    FIRST(h3_res9 ORDER BY dist_facade_m ASC) AS h3_res9,
    FIRST(street_fr ORDER BY dist_facade_m ASC) AS street_fr,
    FIRST(street_nl ORDER BY dist_facade_m ASC) AS street_nl,
    MIN(dist_centroid_m)::DOUBLE AS dist_centroid_m,
    MIN(dist_facade_m)::DOUBLE AS dist_facade_m
FROM tmp_bld_magnet_links GROUP BY entity_id;
