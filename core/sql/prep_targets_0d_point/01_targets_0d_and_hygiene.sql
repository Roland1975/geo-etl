-- core/sql/prep_targets_0d_point/01_targets_0d_and_hygiene.sql
-- VERSION ID: 04
-- [REG-VAL-05], [REG-VAL-08], [GLOBAL-ARC-10], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] 1NF 0D point routing targets, sovereign hygiene filter, NMS poles & origin_res11 colocation.

CREATE OR REPLACE TEMP TABLE tmp_corrob_bld_lu_r11 AS
SELECT COALESCE(NULLIF(h3_res11, 0), h3_to_parent_macro(h3_res12, 11))::BIGINT AS h3_res11,
    BOOL_OR(
        entity_role = 'BUILDING' AND COALESCE(has_name, FALSE)
        AND LOWER(COALESCE(secondary_cat, '')) IN ('town_hall', 'government_office', 'government')
    ) AS has_named_gov_bld,
    BOOL_OR(
        entity_role IN ('BUILDING', 'LAND_USE') AND COALESCE(has_name, FALSE)
        AND LOWER(COALESCE(secondary_cat, '')) = 'hospital'
    ) AS has_named_hosp_poly
FROM {magnet_features_expr}
WHERE COALESCE(NULLIF(h3_res11, 0), h3_to_parent_macro(h3_res12, 11)) > 0
GROUP BY 1;

CREATE OR REPLACE TEMP TABLE tmp_0d_candidates AS
WITH raw_0d AS (
    SELECT f.entity_id::VARCHAR AS entity_id,
        f.entity_role::VARCHAR AS entity_role,
        COALESCE(f.primary_cat, cfg.primary_cat, 'unclassified')::VARCHAR AS primary_cat,
        COALESCE(f.secondary_cat, cfg.secondary_cat, 'unclassified')::VARCHAR AS secondary_cat,
        f.tuple_slug::VARCHAR AS tuple_slug,
        COALESCE(NULLIF(TRIM(f.name_fr), ''), NULLIF(TRIM(f.name_nl), ''), f.tuple_slug)::VARCHAR AS label,
        LOWER(COALESCE(f.name_fr, f.name_nl, '')) AS low_name,
        COALESCE(f.has_explicit_brand, FALSE)::BOOLEAN AS has_explicit_brand,
        COALESCE(NULLIF(TRIM(f.street_fr), ''), NULLIF(TRIM(f.street_nl), ''), '-')::VARCHAR AS street_lbl,
        COALESCE(NULLIF(TRIM(f.house_number), ''), '')::VARCHAR AS house_number,
        f.h3_res12::BIGINT AS h3_res12,
        COALESCE(NULLIF(f.h3_res11, 0), h3_to_parent_macro(f.h3_res12, 11))::BIGINT AS target_res11,
        COALESCE(NULLIF(f.h3_res9, 0), h3_to_parent_macro(COALESCE(NULLIF(f.h3_res11, 0), h3_to_parent_macro(f.h3_res12, 11)), 9))::BIGINT AS target_res9,
        h3_to_parent_macro(COALESCE(NULLIF(f.h3_res11, 0), h3_to_parent_macro(f.h3_res12, 11)), 8)::BIGINT AS target_res8,
        COALESCE(f.dist_facade_m, 0.0)::DOUBLE AS dist_facade_m,
        TRIM(cfg.walk_s_m)::VARCHAR AS walk_s_m,
        TRIM(cfg.bike_s_m)::VARCHAR AS bike_s_m,
        TRIM(cfg.tc_s_m)::VARCHAR AS tc_s_m,
        TRIM(cfg.auto_s_m)::VARCHAR AS auto_s_m
    FROM {magnet_features_expr} f
    JOIN tmp_cfg_routing_tuples cfg ON f.tuple_slug = TRIM(cfg.tuple_slug)
    WHERE UPPER(TRIM(cfg.geom_family)) = '0D_POINT' AND f.entity_role != 'NMS_POLE'
      AND LOWER(TRIM(cfg.enabled)) = 'true' AND TRIM(cfg.routing_stratum) = 'STRATUM_0_DISCRETE_POLE'
      AND COALESCE(NULLIF(f.h3_res11, 0), h3_to_parent_macro(f.h3_res12, 11)) > 0
)
SELECT r.*,
    CASE
        WHEN NOT {enable_hygiene_sql} THEN TRUE
        WHEN r.tuple_slug IN ('poi_government_office__town_hall', 'poi_government_office__government_office') THEN (
            NOT REGEXP_MATCHES(r.low_name, 'auto-ecole|auto-école|annexe|antenne|depot|dépôt|parking')
            AND (
                COALESCE(c.has_named_gov_bld, FALSE)
                OR REGEXP_MATCHES(r.low_name, 'maison communale|h[ôo]tel de ville|stadhuis|gemeentehuis|administration communale|gemeentebestuur')
            )
        )
        WHEN r.tuple_slug = 'poi_hospital__hospital' THEN (
            NOT REGEXP_MATCHES(r.low_name, 'dent|kine|kiné|morgue|opti|auto-ecole|auto-école|veterin|vétérin|pharmacie')
            AND (
                COALESCE(c.has_named_hosp_poly, FALSE)
                OR REGEXP_MATCHES(r.low_name, 'h[ôo]pital|hospital|clinique|ziekenhuis|kliniek|chu|uz|chirec|cavell|moli[èe]re|brugmann|erasme|saint-luc|saint-pierre|bordet|delta|iris|huderf|valida')
            )
        )
        WHEN r.tuple_slug = 'poi_food_and_beverage_store__grocery_store' THEN (
            r.has_explicit_brand
            OR REGEXP_MATCHES(r.low_name, 'delhaize|proxy|shop\s*&\s*go|carrefour|aldi|lidl|colruyt|okay|intermarch|spar|match|albert\s*heijn|jumbo|bio[- ]?planet|f[äa]rm|sequoia|delitraiteur|rob|picard|cora|makro|leader\s*price|netto|atac|tanger|supermarch|supermarkt')
        )
        ELSE TRUE
    END::BOOLEAN AS is_hygiene_valid
FROM raw_0d r
LEFT JOIN tmp_corrob_bld_lu_r11 c ON r.target_res11 = c.h3_res11;

CREATE OR REPLACE TABLE {out_targets_0d_table} AS
WITH joined AS (
    SELECT c.entity_id, c.entity_role, c.tuple_slug, c.label,
        c.target_res11, c.target_res9, c.target_res8,
        (o.origin_res11 IS NOT NULL)::BOOLEAN AS is_colocated_origin_res11,
        ROUND(c.dist_facade_m + COALESCE(m12.d_orig_offset_m, 0.0), 2)::DOUBLE AS d_tgt_offset_m,
        COALESCE(
            o.x_3812,
            ST_X(ST_Transform(ST_Point(h3_cell_to_lng_udf(c.target_res11), h3_cell_to_lat_udf(c.target_res11)), 'OGC:CRS84', 'EPSG:3812', true))
        )::DOUBLE AS x_3812,
        COALESCE(
            o.y_3812,
            ST_Y(ST_Transform(ST_Point(h3_cell_to_lng_udf(c.target_res11), h3_cell_to_lat_udf(c.target_res11)), 'OGC:CRS84', 'EPSG:3812', true))
        )::DOUBLE AS y_3812,
        COALESCE(o.lon, h3_cell_to_lng_udf(c.target_res11))::DOUBLE AS lon,
        COALESCE(o.lat, h3_cell_to_lat_udf(c.target_res11))::DOUBLE AS lat,
        c.walk_s_m, c.bike_s_m, c.tc_s_m, c.auto_s_m
    FROM tmp_0d_candidates c
    LEFT JOIN {origins_res11_expr} o ON c.target_res11 = o.origin_res11
    LEFT JOIN {origin_map_expr} m12 ON c.h3_res12 = m12.h3_res12
    WHERE c.is_hygiene_valid
    QUALIFY row_number() OVER (PARTITION BY c.entity_id ORDER BY is_colocated_origin_res11 DESC, d_tgt_offset_m ASC, c.target_res11 ASC) = 1
),
nms_poles AS (
    SELECT p.pole_id::VARCHAR AS entity_id, 'NMS_POLE'::VARCHAR AS entity_role,
        p.pole_stratum_slug::VARCHAR AS tuple_slug,
        (p.pole_stratum_slug || ' [' || p.selection_regime || ']')::VARCHAR AS label,
        p.target_res11::BIGINT AS target_res11, p.target_res9::BIGINT AS target_res9, p.target_res8::BIGINT AS target_res8,
        (o.origin_res11 IS NOT NULL)::BOOLEAN AS is_colocated_origin_res11,
        COALESCE(p.d_tgt_offset_m, 0.0)::DOUBLE AS d_tgt_offset_m,
        COALESCE(o.x_3812, p.x_3812)::DOUBLE AS x_3812, COALESCE(o.y_3812, p.y_3812)::DOUBLE AS y_3812,
        COALESCE(o.lon, p.lon)::DOUBLE AS lon, COALESCE(o.lat, p.lat)::DOUBLE AS lat,
        TRIM(cfg.walk_s_m)::VARCHAR AS walk_s_m, TRIM(cfg.bike_s_m)::VARCHAR AS bike_s_m,
        TRIM(cfg.tc_s_m)::VARCHAR AS tc_s_m, TRIM(cfg.auto_s_m)::VARCHAR AS auto_s_m
    FROM {elected_poles_expr} p
    JOIN tmp_cfg_routing_tuples cfg ON p.pole_stratum_slug = TRIM(cfg.tuple_slug)
    LEFT JOIN {origins_res11_expr} o ON p.target_res11 = o.origin_res11
    WHERE p.target_res11 > 0 AND LOWER(TRIM(cfg.enabled)) = 'true'
)
SELECT entity_id::VARCHAR AS entity_id, entity_role::VARCHAR AS entity_role,
    tuple_slug::VARCHAR AS tuple_slug, label::VARCHAR AS label,
    target_res11::BIGINT AS target_res11, target_res9::BIGINT AS target_res9, target_res8::BIGINT AS target_res8,
    is_colocated_origin_res11::BOOLEAN AS is_colocated_origin_res11, d_tgt_offset_m::DOUBLE AS d_tgt_offset_m,
    x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat,
    walk_s_m::VARCHAR AS walk_s_m, bike_s_m::VARCHAR AS bike_s_m, tc_s_m::VARCHAR AS tc_s_m, auto_s_m::VARCHAR AS auto_s_m
FROM (SELECT * FROM joined UNION ALL SELECT * FROM nms_poles)
ORDER BY target_res11 ASC, tuple_slug ASC, entity_id ASC;
