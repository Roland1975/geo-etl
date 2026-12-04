-- core/sql/overture_build_division_store/02_merged_filtered_view.sql
-- [REG-DL-01] [REG-DL-03] Multi-country classification, Ostbelgien DE override, L4_LU county fix & 5-code language_zone.

CREATE OR REPLACE TEMP VIEW v_ov_div_filtered AS
WITH country_nodes AS (
    SELECT division_id, ANY_VALUE(country) AS country FROM (
        SELECT division_id, NULLIF(TRIM(CAST(country AS VARCHAR)), '') AS country FROM tmp_div_nodes WHERE LOWER(TRIM(COALESCE(subtype, ''))) IN ('country', 'dependency') AND NULLIF(TRIM(CAST(country AS VARCHAR)), '') IS NOT NULL
        UNION ALL
        SELECT division_id, NULLIF(TRIM(CAST(country AS VARCHAR)), '') AS country FROM tmp_div_areas WHERE LOWER(TRIM(COALESCE(subtype, ''))) IN ('country', 'dependency') AND NULLIF(TRIM(CAST(country AS VARCHAR)), '') IS NOT NULL
    ) GROUP BY 1
),
merged_raw AS (
    SELECT COALESCE(a.division_id, n.division_id) AS division_id, COALESCE(n.parent_division_id, hl.parent_id) AS parent_division_id,
        LOWER(TRIM(COALESCE(NULLIF(a.subtype, ''), n.subtype, hl.step_subtype))) AS subtype, COALESCE(a.admin_level, n.admin_level) AS admin_level,
        COALESCE(
            NULLIF(a.country, ''), NULLIF(n.country, ''), anc_c.country, NULLIF(hl.inferred_country, ''),
            CASE WHEN strpos(COALESCE(NULLIF(a.region, ''), NULLIF(n.region, ''), ''), '-') = 3 THEN UPPER(LEFT(COALESCE(NULLIF(a.region, ''), NULLIF(n.region, '')), 2)) END
        ) AS country,
        CASE WHEN LOWER(TRIM(COALESCE(NULLIF(a.subtype, ''), n.subtype, hl.step_subtype))) IN ('country', 'dependency') THEN NULL
             ELSE COALESCE(NULLIF(a.region, ''), NULLIF(n.region, ''), NULLIF(hl.inferred_region, '')) END AS region,
        COALESCE(NULLIF(a.name, ''), n.name, hl.step_name) AS raw_name, COALESCE(NULLIF(a.name_fr, ''), n.name_fr) AS raw_name_fr,
        COALESCE(NULLIF(a.name_nl, ''), n.name_nl) AS raw_name_nl, COALESCE(NULLIF(a.name_de, ''), n.name_de) AS raw_name_de,
        COALESCE(NULLIF(a.name_lb, ''), n.name_lb) AS raw_name_lb, n.local_type,
        a.area_geom_wgs84, n.node_geom_wgs84, COALESCE(a.area_geom_wgs84, n.node_geom_wgs84, hl.synth_geom_wgs84) AS eff_geom_wgs84,
        (a.area_geom_wgs84 IS NOT NULL AND ST_IsEmpty(a.area_geom_wgs84) = FALSE) AS has_area_poly,
        hl.parent_subtype AS hl_parent_subtype, hl.ancestor_locality_id, hl.ancestor_locality_name,
        hl.ancestor_county_id, hl.ancestor_localadmin_id, hl.ancestor_region_id, hl.ancestor_country_id
    FROM tmp_div_areas AS a
    FULL OUTER JOIN tmp_div_nodes AS n ON a.division_id = n.division_id
    LEFT JOIN tmp_hierarchy_links AS hl ON COALESCE(a.division_id, n.division_id) = hl.child_id
    LEFT JOIN country_nodes AS anc_c ON anc_c.division_id = COALESCE(hl.ancestor_country_id, n.parent_division_id)
),
merged AS (
    SELECT m.*, COALESCE(NULLIF(m.hl_parent_subtype, ''), LOWER(TRIM(p.subtype))) AS parent_subtype,
        EXISTS (SELECT 1 FROM merged_raw AS c WHERE c.country = m.country AND c.region = m.region AND c.subtype IN ('county', 'macrocounty')) AS region_has_county
    FROM merged_raw AS m LEFT JOIN merged_raw AS p ON m.parent_division_id = p.division_id
    WHERE m.eff_geom_wgs84 IS NOT NULL AND m.country IS NOT NULL
),
matched_rules AS (
    SELECT m.*, CAST(cfg.hierarchy_level AS INTEGER) AS hierarchy_level, cfg.rule_id, cfg.level_slug,
        CAST(TRIM(cfg.point_fallback_buffer_m) AS DOUBLE) AS rule_buffer_m, CAST(TRIM(cfg.fallback_to_level) AS INTEGER) AS fallback_to_level,
        CASE WHEN cfg.language_zone != '*' THEN cfg.language_zone
             WHEN m.region = 'BE-BRU' THEN 'FR_NL' WHEN m.region = 'BE-WAL' THEN 'FR' WHEN m.region = 'BE-VLG' THEN 'NL'
             WHEN m.country = 'BE' THEN 'FR_NL' WHEN m.country = 'FR' THEN 'FR' WHEN m.country = 'NL' THEN 'NL'
             WHEN m.country = 'DE' THEN 'DE' WHEN m.country = 'LU' THEN 'FR_DE_LB' ELSE 'FR_NL' END AS language_zone,
        CASE WHEN cfg.match_names_pipe != '*' THEN 0 ELSE 1 END AS name_prio,
        CASE WHEN cfg.region_scope = m.region THEN 0 WHEN TRIM(cfg.country_iso2) = m.country THEN 1 ELSE 2 END AS scope_prio
    FROM merged AS m
    JOIN tmp_cfg_overture_division_levels AS cfg
      ON LOWER(TRIM(cfg.enabled)) = 'true'
     AND (TRIM(cfg.country_iso2) = '*' OR TRIM(cfg.country_iso2) = m.country)
     AND (cfg.region_scope = '*' OR cfg.region_scope = m.region OR (m.subtype = 'localadmin' AND NOT m.region_has_county AND LOWER(TRIM(cfg.is_extra_provincial_fallback)) = 'true'))
     AND list_contains(string_split(cfg.overture_subtypes_pipe, '|'), m.subtype)
     AND (list_contains(string_split(cfg.parent_subtypes_pipe, '|'), '*') OR list_contains(string_split(cfg.parent_subtypes_pipe, '|'), COALESCE(m.parent_subtype, '*')))
     AND (cfg.match_names_pipe = '*' OR list_contains(string_split(LOWER(cfg.match_names_pipe), '|'), LOWER(COALESCE(m.raw_name, ''))) OR list_contains(string_split(LOWER(cfg.match_names_pipe), '|'), LOWER(COALESCE(m.raw_name_de, ''))) OR list_contains(string_split(LOWER(cfg.match_names_pipe), '|'), LOWER(COALESCE(m.ancestor_locality_name, ''))))
     AND (
          m.subtype != 'locality'
          OR (CAST(cfg.hierarchy_level AS INTEGER) = 4 AND LOWER(TRIM(cfg.require_area_polygon)) = 'true' AND m.has_area_poly = TRUE AND COALESCE(m.parent_subtype, '') != 'locality')
          OR (CAST(cfg.hierarchy_level AS INTEGER) = 5 AND (
              COALESCE(m.parent_subtype, '') = 'locality' OR m.has_area_poly = FALSE
              OR NOT EXISTS (
                  SELECT 1 FROM tmp_cfg_overture_division_levels AS c4
                  WHERE LOWER(TRIM(c4.enabled)) = 'true' AND CAST(c4.hierarchy_level AS INTEGER) = 4
                    AND (TRIM(c4.country_iso2) = '*' OR TRIM(c4.country_iso2) = m.country)
                    AND list_contains(string_split(c4.overture_subtypes_pipe, '|'), 'locality')
              )
          ))
     )
    QUALIFY row_number() OVER (PARTITION BY m.division_id ORDER BY name_prio ASC, scope_prio ASC, CAST(cfg.hierarchy_level AS INTEGER) ASC, cfg.rule_id ASC) = 1
)
SELECT r.* EXCLUDE (raw_name, raw_name_fr, raw_name_nl, raw_name_de, raw_name_lb, name_prio, scope_prio),
    r.raw_name AS name,
    CASE WHEN r.raw_name_fr IS NOT NULL THEN r.raw_name_fr
         WHEN r.language_zone = 'FR_NL' AND strpos(COALESCE(r.raw_name, ''), ' - ') > 0 THEN NULLIF(TRIM(split_part(r.raw_name, ' - ', 1)), '')
         WHEN r.language_zone IN ('FR', 'FR_NL', 'FR_DE_LB') THEN r.raw_name ELSE NULL END AS name_fr,
    CASE WHEN r.raw_name_nl IS NOT NULL THEN r.raw_name_nl
         WHEN r.language_zone = 'FR_NL' AND strpos(COALESCE(r.raw_name, ''), ' - ') > 0 THEN NULLIF(TRIM(split_part(r.raw_name, ' - ', 2)), '')
         WHEN r.language_zone IN ('NL', 'FR_NL') THEN r.raw_name ELSE NULL END AS name_nl,
    CASE WHEN r.raw_name_de IS NOT NULL THEN r.raw_name_de
         WHEN r.language_zone IN ('DE', 'FR_DE_LB') THEN r.raw_name ELSE NULL END AS name_de,
    CASE WHEN r.raw_name_lb IS NOT NULL THEN r.raw_name_lb
         WHEN r.language_zone = 'FR_DE_LB' THEN r.raw_name ELSE NULL END AS name_lb,
    CASE WHEN r.language_zone = 'FR' THEN COALESCE(r.raw_name_fr, r.raw_name)
         WHEN r.language_zone = 'NL' THEN COALESCE(r.raw_name_nl, r.raw_name)
         WHEN r.language_zone = 'DE' THEN COALESCE(r.raw_name_de, r.raw_name)
         WHEN r.language_zone = 'FR_DE_LB' THEN COALESCE(r.raw_name_lb, r.raw_name_fr, r.raw_name_de, r.raw_name)
         ELSE r.raw_name END AS name_local
FROM matched_rules AS r WHERE r.hierarchy_level BETWEEN 1 AND 5;
