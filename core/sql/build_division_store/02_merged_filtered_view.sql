-- core/sql/build_division_store/02_merged_filtered_view.sql
-- [REG-DL-01] Data-Driven multi-country regionalized classification via division_levels_cfg.csv.

CREATE OR REPLACE TEMP VIEW v_div_filtered AS
WITH default_reg AS (
    SELECT COALESCE(
        (SELECT FIRST(region) FROM tmp_div_areas WHERE region IS NOT NULL AND TRIM(region) != ''),
        (SELECT FIRST(region) FROM tmp_div_nodes WHERE region IS NOT NULL AND TRIM(region) != ''),
        '{default_region_scope}'
    ) AS fallback_region
),
merged_raw AS (
    SELECT
        COALESCE(a.division_id, n.division_id) AS division_id,
        COALESCE(n.parent_division_id, hl.parent_id) AS parent_division_id,
        LOWER(TRIM(COALESCE(NULLIF(a.subtype, ''), n.subtype, hl.step_subtype))) AS subtype,
        COALESCE(a.admin_level, n.admin_level) AS admin_level,
        COALESCE(NULLIF(a.country, ''), n.country, hl.inferred_country, '{default_country_iso2}') AS country,
        CASE
            WHEN LOWER(TRIM(COALESCE(NULLIF(a.subtype, ''), n.subtype, hl.step_subtype))) IN ('country', 'dependency') THEN NULL
            ELSE COALESCE(NULLIF(a.region, ''), n.region, hl.inferred_region, (SELECT fallback_region FROM default_reg))
        END AS region,
        COALESCE(NULLIF(a.name, ''), n.name, hl.step_name) AS name,
        COALESCE(NULLIF(a.name_fr, ''), n.name_fr, NULLIF(a.name, ''), n.name, hl.step_name) AS name_fr,
        COALESCE(NULLIF(a.name_nl, ''), n.name_nl, NULLIF(a.name, ''), n.name, hl.step_name) AS name_nl,
        a.area_geom_wgs84,
        n.node_geom_wgs84,
        COALESCE(a.area_geom_wgs84, n.node_geom_wgs84, hl.synth_geom_wgs84) AS eff_geom_wgs84,
        (a.area_geom_wgs84 IS NOT NULL AND ST_IsEmpty(a.area_geom_wgs84) = FALSE) AS has_area_poly,
        hl.parent_subtype AS hl_parent_subtype,
        hl.ancestor_locality_id,
        hl.ancestor_county_id,
        hl.ancestor_localadmin_id,
        hl.ancestor_region_id,
        hl.ancestor_country_id
    FROM tmp_div_areas a
    FULL OUTER JOIN tmp_div_nodes n ON a.division_id = n.division_id
    LEFT JOIN tmp_hierarchy_links hl ON COALESCE(a.division_id, n.division_id) = hl.child_id
),
merged AS (
    SELECT
        m.*,
        COALESCE(
            NULLIF(m.hl_parent_subtype, ''),
            LOWER(TRIM(p.subtype))
        ) AS parent_subtype,
        EXISTS (
            SELECT 1 FROM merged_raw c
            WHERE c.region = m.region AND c.subtype IN ('county', 'macrocounty')
        ) AS region_has_county
    FROM merged_raw m
    LEFT JOIN merged_raw p ON m.parent_division_id = p.division_id
    WHERE m.eff_geom_wgs84 IS NOT NULL
),
matched_rules AS (
    SELECT
        m.*,
        CAST(cfg.hierarchy_level AS INTEGER) AS hierarchy_level,
        cfg.rule_id,
        cfg.level_slug,
        CAST(TRIM(cfg.point_fallback_buffer_m) AS DOUBLE) AS rule_buffer_m,
        CAST(TRIM(cfg.fallback_to_level) AS INTEGER) AS fallback_to_level,
        CASE WHEN cfg.region_scope = m.region THEN 0 ELSE 1 END AS scope_prio
    FROM merged m
    JOIN tmp_cfg_division_levels cfg
      ON (TRIM(cfg.country_iso2) = '*' OR TRIM(cfg.country_iso2) = m.country) AND (
          cfg.region_scope = 'ALL'
          OR cfg.region_scope = COALESCE(m.region, '{default_region_scope}')
          OR (m.subtype = 'localadmin' AND NOT m.region_has_county AND LOWER(TRIM(cfg.is_extra_provincial_fallback)) = 'true')
      )
     AND list_contains(string_split(cfg.overture_subtypes_pipe, '|'), m.subtype)
     AND (
          list_contains(string_split(cfg.parent_subtypes_pipe, '|'), 'ANY')
          OR list_contains(string_split(cfg.parent_subtypes_pipe, '|'), COALESCE(m.parent_subtype, 'ANY'))
     )
     AND (
          m.subtype != 'locality'
          OR (
              CAST(cfg.hierarchy_level AS INTEGER) = 4
              AND LOWER(TRIM(cfg.require_area_polygon)) = 'true'
              AND m.has_area_poly = TRUE
              AND COALESCE(m.parent_subtype, '') != 'locality'
          )
          OR (
              CAST(cfg.hierarchy_level AS INTEGER) = 5
              AND (COALESCE(m.parent_subtype, '') = 'locality' OR m.has_area_poly = FALSE)
          )
     )
    QUALIFY row_number() OVER (
        PARTITION BY m.division_id
        ORDER BY scope_prio ASC, CAST(cfg.hierarchy_level AS INTEGER) ASC, cfg.rule_id ASC
    ) = 1
)
SELECT *
FROM matched_rules
WHERE hierarchy_level BETWEEN 1 AND 5;
