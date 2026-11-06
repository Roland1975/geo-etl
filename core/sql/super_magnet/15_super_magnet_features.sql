-- core/sql/super_magnet/15_super_magnet_features.sql
-- VERSION ID: 01
-- [REG-SUPER-01] Materializes super_magnet_features (1-M facade links across 5 entity roles).

CREATE OR REPLACE TABLE {out_magnet_features_table} AS
WITH unified AS (
    SELECT b.entity_id, 'BUILDING'::VARCHAR AS entity_role, 'buildings'::VARCHAR AS theme, 'building'::VARCHAR AS type,
        b.has_name, (b.n_addrs > 0)::BOOLEAN AS has_bosa_address, b.primary_cat, b.secondary_cat,
        ('bld_' || LOWER(b.primary_cat) || '__' || LOWER(b.secondary_cat))::VARCHAR AS tuple_slug,
        b.name_fr, b.name_nl, COALESCE(b.bosa_street_fr, bl.street_fr) AS street_fr, COALESCE(b.bosa_street_nl, bl.street_nl) AS street_nl,
        b.bosa_number AS house_number, NULL::VARCHAR AS unit, b.bosa_postcode AS postcode,
        bl.segment_id, bl.magnet_id, COALESCE(b.bosa_magnet_ids, bl.magnet_ids, []::VARCHAR[]) AS magnet_ids,
        bl.h3_res12, bl.h3_res11, COALESCE(bl.h3_res9, b.h3_r9) AS h3_res9, bl.dist_centroid_m, bl.dist_facade_m
    FROM tmp_bld_3d_enriched b LEFT JOIN tmp_bld_links_agg bl ON b.entity_id = bl.entity_id
    UNION ALL SELECT entity_id, 'LAND_USE'::VARCHAR, 'base'::VARCHAR, 'land_use'::VARCHAR, has_name, FALSE::BOOLEAN,
        primary_cat, secondary_cat, tuple_slug, name_fr, name_nl, street_fr, street_nl, NULL::VARCHAR, NULL::VARCHAR, NULL::VARCHAR,
        segment_id, magnet_id, magnet_ids, h3_res12, h3_res11, h3_res9, dist_centroid_m, dist_facade_m FROM tmp_lu_magnet_links
    UNION ALL SELECT entity_id, 'ADDRESS'::VARCHAR, 'addresses'::VARCHAR, 'address'::VARCHAR, TRUE::BOOLEAN, TRUE::BOOLEAN,
        COALESCE(postcode, '<NULL>')::VARCHAR, COALESCE(street_fr, street_nl, '<NULL>')::VARCHAR,
        'addr_bosa__official'::VARCHAR, NULL::VARCHAR, NULL::VARCHAR, street_fr, street_nl, house_number, unit, postcode,
        segment_id, magnet_id, CASE WHEN magnet_id IS NOT NULL THEN [magnet_id] ELSE []::VARCHAR[] END,
        h3_res12, h3_res11, COALESCE(h3_res9, h3_r9), dist_centroid_m, dist_facade_m FROM tmp_addr_magnet_links
    UNION ALL SELECT entity_id, 'POI'::VARCHAR, 'places'::VARCHAR, 'place'::VARCHAR, has_name, (building_id IS NOT NULL)::BOOLEAN,
        primary_cat, secondary_cat, tuple_slug, name_fr, name_nl, street_fr, street_nl, NULL::VARCHAR, NULL::VARCHAR, postcode,
        segment_id, magnet_id, magnet_ids, h3_res12, h3_res11, h3_res9, dist_centroid_m, dist_facade_m FROM tmp_poi_magnet_links
    UNION ALL SELECT entity_id, 'TRANSIT_STOP'::VARCHAR, 'transit'::VARCHAR, 'stop'::VARCHAR, has_name, FALSE::BOOLEAN,
        primary_cat, secondary_cat, tuple_slug, name_fr, name_nl, street_fr, street_nl, NULL::VARCHAR, NULL::VARCHAR, NULL::VARCHAR,
        segment_id, magnet_id, magnet_ids, h3_res12, h3_res11, h3_res9, dist_m, dist_m FROM tmp_stop_magnet_links
)
SELECT u.entity_id::VARCHAR AS entity_id, u.entity_role::VARCHAR AS entity_role, u.theme::VARCHAR AS theme, u.type::VARCHAR AS type,
    COALESCE(u.has_name, FALSE)::BOOLEAN AS has_name, COALESCE(u.has_bosa_address, FALSE)::BOOLEAN AS has_bosa_address,
    u.primary_cat::VARCHAR AS primary_cat, u.secondary_cat::VARCHAR AS secondary_cat, u.tuple_slug::VARCHAR AS tuple_slug,
    u.name_fr::VARCHAR AS name_fr, u.name_nl::VARCHAR AS name_nl, u.street_fr::VARCHAR AS street_fr, u.street_nl::VARCHAR AS street_nl,
    u.house_number::VARCHAR AS house_number, u.unit::VARCHAR AS unit, u.postcode::VARCHAR AS postcode,
    u.segment_id::VARCHAR AS segment_id, u.magnet_id::VARCHAR AS magnet_id, u.magnet_ids::VARCHAR[] AS magnet_ids,
    u.h3_res12::BIGINT AS h3_res12, u.h3_res11::BIGINT AS h3_res11, u.h3_res9::BIGINT AS h3_res9,
    COALESCE(pd.div_hash_id, pd9.div_hash_id, 0)::BIGINT AS div_hash_id,
    u.dist_centroid_m::DOUBLE AS dist_centroid_m, u.dist_facade_m::DOUBLE AS dist_facade_m
FROM unified u LEFT JOIN tmp_point_divisions pd ON u.h3_res12 = pd.pt_key LEFT JOIN tmp_point_divisions pd9 ON -u.h3_res9 = pd9.pt_key
ORDER BY COALESCE(u.h3_res12, 0) ASC, u.entity_role ASC, u.entity_id ASC;
