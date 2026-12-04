-- core/sql/prep_targets_0d_point/01_targets_0d_and_hygiene.sql
-- [REG-VAL-05], [REG-VAL-08], [GLOBAL-ARC-10], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] 1NF 0D point routing targets, sovereign hygiene filter, NMS poles & origin_res11 colocation.

CREATE OR REPLACE TEMP TABLE tmp_corrob_bld_lu_r11 AS
WITH RECURSIVE hyg_src AS (
    SELECT TRIM(h.tuple_slug)::VARCHAR AS tuple_slug, TRIM(h.corrob_roles_pipe)::VARCHAR AS roles_pipe, TRIM(h.corrob_sec_cats_pipe)::VARCHAR AS cats_pipe
    FROM tmp_cfg_targets_0d_hygiene h WHERE LOWER(TRIM(h.enabled)) = 'true' AND TRIM(h.corrob_roles_pipe) != 'NONE' AND TRIM(h.corrob_sec_cats_pipe) != 'NONE'
),
hyg_roles(tuple_slug, corrob_role, rest) AS (
    SELECT tuple_slug, TRIM(split_part(roles_pipe, '|', 1)), CASE WHEN contains(roles_pipe, '|') THEN substr(roles_pipe, strpos(roles_pipe, '|') + 1) ELSE '' END FROM hyg_src
    UNION ALL SELECT tuple_slug, TRIM(split_part(rest, '|', 1)), CASE WHEN contains(rest, '|') THEN substr(rest, strpos(rest, '|') + 1) ELSE '' END FROM hyg_roles WHERE rest != ''
),
hyg_cats(tuple_slug, corrob_sec_cat, rest) AS (
    SELECT tuple_slug, LOWER(TRIM(split_part(cats_pipe, '|', 1))), CASE WHEN contains(cats_pipe, '|') THEN substr(cats_pipe, strpos(cats_pipe, '|') + 1) ELSE '' END FROM hyg_src
    UNION ALL SELECT tuple_slug, LOWER(TRIM(split_part(rest, '|', 1))), CASE WHEN contains(rest, '|') THEN substr(rest, strpos(rest, '|') + 1) ELSE '' END FROM hyg_cats WHERE rest != ''
),
hyg_pairs AS (SELECT DISTINCT r.tuple_slug, r.corrob_role, c.corrob_sec_cat FROM hyg_roles r JOIN hyg_cats c ON r.tuple_slug = c.tuple_slug WHERE r.corrob_role != '' AND c.corrob_sec_cat != '')
SELECT DISTINCT COALESCE(NULLIF(f.h3_res11, 0), h3_to_parent_macro(f.h3_res12, 11))::BIGINT AS h3_res11, hc.tuple_slug::VARCHAR AS tuple_slug
FROM {magnet_features_expr} f JOIN hyg_pairs hc ON f.entity_role = hc.corrob_role AND LOWER(COALESCE(f.secondary_cat, '')) = hc.corrob_sec_cat
WHERE COALESCE(f.has_name, FALSE) AND COALESCE(NULLIF(f.h3_res11, 0), h3_to_parent_macro(f.h3_res12, 11)) > 0;

CREATE OR REPLACE TEMP TABLE tmp_0d_candidates AS
WITH raw_0d AS (
    SELECT f.entity_id::VARCHAR AS entity_id, f.entity_role::VARCHAR AS entity_role,
        COALESCE(f.primary_cat, TRIM(cfg.primary_cat))::VARCHAR AS primary_cat,
        COALESCE(f.secondary_cat, TRIM(cfg.secondary_cat))::VARCHAR AS secondary_cat,
        f.tuple_slug::VARCHAR AS tuple_slug,
        COALESCE(NULLIF(TRIM(f.name_fr), ''), NULLIF(TRIM(f.name_nl), ''), f.tuple_slug)::VARCHAR AS label,
        REPLACE(LOWER(CONCAT_WS(' ', NULLIF(TRIM(f.name_fr), ''), NULLIF(TRIM(f.name_nl), ''))), 'ß', 'ss') AS low_name,
        COALESCE(f.has_explicit_brand, FALSE)::BOOLEAN AS has_explicit_brand,
        COALESCE(NULLIF(TRIM(f.street_fr), ''), NULLIF(TRIM(f.street_nl), ''), '-')::VARCHAR AS street_lbl,
        COALESCE(NULLIF(TRIM(f.house_number), ''), '')::VARCHAR AS house_number,
        f.h3_res12::BIGINT AS h3_res12,
        COALESCE(NULLIF(f.h3_res11, 0), h3_to_parent_macro(f.h3_res12, 11))::BIGINT AS target_res11,
        COALESCE(NULLIF(f.h3_res9, 0), h3_to_parent_macro(COALESCE(NULLIF(f.h3_res11, 0), h3_to_parent_macro(f.h3_res12, 11)), 9))::BIGINT AS target_res9,
        h3_to_parent_macro(COALESCE(NULLIF(f.h3_res11, 0), h3_to_parent_macro(f.h3_res12, 11)), 8)::BIGINT AS target_res8,
        COALESCE(f.dist_facade_m, 0.0)::DOUBLE AS dist_facade_m,
        TRIM(cfg.walk_s_m)::VARCHAR AS walk_s_m, TRIM(cfg.bike_s_m)::VARCHAR AS bike_s_m, TRIM(cfg.tc_s_m)::VARCHAR AS tc_s_m, TRIM(cfg.auto_s_m)::VARCHAR AS auto_s_m
    FROM {magnet_features_expr} f JOIN tmp_cfg_routing_tuples cfg ON f.tuple_slug = TRIM(cfg.tuple_slug)
    WHERE UPPER(TRIM(cfg.geom_family)) = '0D_POINT' AND f.entity_role != 'NMS_POLE'
      AND LOWER(TRIM(cfg.enabled)) = 'true' AND TRIM(cfg.routing_stratum) = 'STRATUM_0_DISCRETE_POLE'
      AND COALESCE(NULLIF(f.h3_res11, 0), h3_to_parent_macro(f.h3_res12, 11)) > 0
),
hyg_rules AS (
    SELECT TRIM(h.tuple_slug) AS tuple_slug,
        string_agg(TRIM(h.exclude_name_regex), '|' ORDER BY TRIM(h.rule_id)) FILTER (WHERE TRIM(h.exclude_name_regex) != 'NONE') AS excl_re,
        string_agg(TRIM(h.include_name_regex), '|' ORDER BY TRIM(h.rule_id)) FILTER (WHERE TRIM(h.include_name_regex) != 'NONE') AS incl_re,
        BOOL_OR(TRIM(h.corrob_roles_pipe) != 'NONE' AND TRIM(h.corrob_sec_cats_pipe) != 'NONE') AS has_corrob,
        BOOL_OR(LOWER(TRIM(h.allow_explicit_brand)) = 'true') AS allow_brand
    FROM tmp_cfg_targets_0d_hygiene h WHERE LOWER(TRIM(h.enabled)) = 'true' GROUP BY 1
)
SELECT r.*,
    CASE
        WHEN NOT {enable_hygiene_sql} OR hr.tuple_slug IS NULL THEN TRUE
        ELSE (
            (hr.excl_re IS NULL OR NOT REGEXP_MATCHES(r.low_name, hr.excl_re))
            AND (
                (hr.has_corrob AND c.h3_res11 IS NOT NULL)
                OR (hr.allow_brand AND r.has_explicit_brand)
                OR (hr.incl_re IS NOT NULL AND REGEXP_MATCHES(r.low_name, hr.incl_re))
            )
        )
    END::BOOLEAN AS is_hygiene_valid
FROM raw_0d r
LEFT JOIN hyg_rules hr ON r.tuple_slug = hr.tuple_slug
LEFT JOIN tmp_corrob_bld_lu_r11 c ON r.target_res11 = c.h3_res11 AND r.tuple_slug = c.tuple_slug;

CREATE OR REPLACE TABLE {out_targets_0d_table} AS
WITH joined AS (
    SELECT c.entity_id, c.entity_role, c.tuple_slug, c.label, c.target_res11, c.target_res9, c.target_res8,
        (o.origin_res11 IS NOT NULL)::BOOLEAN AS is_colocated_origin_res11,
        ROUND(c.dist_facade_m + COALESCE(m12.d_orig_offset_m, 0.0), 2)::DOUBLE AS d_tgt_offset_m,
        COALESCE(o.x_3812, ST_X(ST_Transform(ST_Point(h3_cell_to_lng_udf(c.target_res11), h3_cell_to_lat_udf(c.target_res11)), 'OGC:CRS84', '{metric_crs}', true)))::DOUBLE AS x_3812,
        COALESCE(o.y_3812, ST_Y(ST_Transform(ST_Point(h3_cell_to_lng_udf(c.target_res11), h3_cell_to_lat_udf(c.target_res11)), 'OGC:CRS84', '{metric_crs}', true)))::DOUBLE AS y_3812,
        COALESCE(o.lon, h3_cell_to_lng_udf(c.target_res11))::DOUBLE AS lon, COALESCE(o.lat, h3_cell_to_lat_udf(c.target_res11))::DOUBLE AS lat,
        c.walk_s_m, c.bike_s_m, c.tc_s_m, c.auto_s_m
    FROM tmp_0d_candidates c LEFT JOIN {origins_res11_expr} o ON c.target_res11 = o.origin_res11 LEFT JOIN {origin_map_expr} m12 ON c.h3_res12 = m12.h3_res12
    WHERE c.is_hygiene_valid
    QUALIFY row_number() OVER (PARTITION BY c.entity_id ORDER BY is_colocated_origin_res11 DESC, d_tgt_offset_m ASC, c.target_res11 ASC) = 1
),
nms_poles AS (
    SELECT p.pole_id::VARCHAR AS entity_id, 'NMS_POLE'::VARCHAR AS entity_role, p.pole_stratum_slug::VARCHAR AS tuple_slug,
        (p.pole_stratum_slug || ' [' || p.selection_regime || ']')::VARCHAR AS label,
        p.target_res11::BIGINT AS target_res11, p.target_res9::BIGINT AS target_res9, p.target_res8::BIGINT AS target_res8,
        (o.origin_res11 IS NOT NULL)::BOOLEAN AS is_colocated_origin_res11, COALESCE(p.d_tgt_offset_m, 0.0)::DOUBLE AS d_tgt_offset_m,
        COALESCE(o.x_3812, p.x_3812)::DOUBLE AS x_3812, COALESCE(o.y_3812, p.y_3812)::DOUBLE AS y_3812,
        COALESCE(o.lon, p.lon)::DOUBLE AS lon, COALESCE(o.lat, p.lat)::DOUBLE AS lat,
        TRIM(cfg.walk_s_m)::VARCHAR AS walk_s_m, TRIM(cfg.bike_s_m)::VARCHAR AS bike_s_m, TRIM(cfg.tc_s_m)::VARCHAR AS tc_s_m, TRIM(cfg.auto_s_m)::VARCHAR AS auto_s_m
    FROM {elected_poles_expr} p JOIN tmp_cfg_routing_tuples cfg ON p.pole_stratum_slug = TRIM(cfg.tuple_slug) LEFT JOIN {origins_res11_expr} o ON p.target_res11 = o.origin_res11
    WHERE p.target_res11 > 0 AND LOWER(TRIM(cfg.enabled)) = 'true'
)
SELECT entity_id::VARCHAR AS entity_id, entity_role::VARCHAR AS entity_role, tuple_slug::VARCHAR AS tuple_slug, label::VARCHAR AS label,
    target_res11::BIGINT AS target_res11, target_res9::BIGINT AS target_res9, target_res8::BIGINT AS target_res8,
    is_colocated_origin_res11::BOOLEAN AS is_colocated_origin_res11, d_tgt_offset_m::DOUBLE AS d_tgt_offset_m,
    x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat,
    walk_s_m::VARCHAR AS walk_s_m, bike_s_m::VARCHAR AS bike_s_m, tc_s_m::VARCHAR AS tc_s_m, auto_s_m::VARCHAR AS auto_s_m
FROM (SELECT * FROM joined UNION ALL SELECT * FROM nms_poles)
ORDER BY target_res11 ASC, tuple_slug ASC, entity_id ASC;
