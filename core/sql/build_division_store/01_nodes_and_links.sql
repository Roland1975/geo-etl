-- core/sql/build_division_store/01_nodes_and_links.sql
-- [REG-DL-01] Unpacks hierarchies[1] to synthesize missing parent nodes and resolve regional lineage links.

CREATE OR REPLACE TEMP TABLE tmp_toi_raw_divs AS
SELECT d.* FROM {div_expr} AS d WHERE d.id IN (SELECT a.division_id FROM tmp_div_areas AS a) OR (d.geometry IS NOT NULL AND {bbox_cond});

CREATE OR REPLACE TEMP TABLE tmp_hierarchy_chains AS
WITH raw_h AS (
    SELECT id AS leaf_id, NULLIF(TRIM(CAST(misc.country AS VARCHAR)), '') AS leaf_country,
        NULLIF(TRIM(CAST(misc.region AS VARCHAR)), '') AS leaf_region, geometry AS leaf_geom_wgs84,
        misc.hierarchy AS h, generate_subscripts(misc.hierarchy, 1) AS idx
    FROM tmp_toi_raw_divs WHERE misc.hierarchy IS NOT NULL AND len(misc.hierarchy) >= 1
)
SELECT leaf_id, leaf_country, leaf_region, leaf_geom_wgs84, idx,
    NULLIF(TRIM(CAST(h[idx].division_id AS VARCHAR)), '') AS step_id,
    LOWER(TRIM(COALESCE(CAST(h[idx].subtype AS VARCHAR), ''))) AS step_subtype,
    NULLIF(TRIM(COALESCE(CAST(h[idx]."name" AS VARCHAR), '')), '') AS step_name,
    LAG(NULLIF(TRIM(CAST(h[idx].division_id AS VARCHAR)), '')) OVER (PARTITION BY leaf_id ORDER BY idx ASC) AS parent_id,
    LAG(LOWER(TRIM(COALESCE(CAST(h[idx].subtype AS VARCHAR), '')))) OVER (PARTITION BY leaf_id ORDER BY idx ASC) AS parent_subtype,
    LAST_VALUE(CASE WHEN LOWER(TRIM(COALESCE(h[idx].subtype, ''))) = 'locality' THEN h[idx].division_id END IGNORE NULLS)
        OVER (PARTITION BY leaf_id ORDER BY idx ASC ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS ancestor_locality_id,
    LAST_VALUE(CASE WHEN LOWER(TRIM(COALESCE(h[idx].subtype, ''))) IN ('county', 'macrocounty') THEN h[idx].division_id END IGNORE NULLS)
        OVER (PARTITION BY leaf_id ORDER BY idx ASC ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS ancestor_county_id,
    LAST_VALUE(CASE WHEN LOWER(TRIM(COALESCE(h[idx].subtype, ''))) = 'localadmin' THEN h[idx].division_id END IGNORE NULLS)
        OVER (PARTITION BY leaf_id ORDER BY idx ASC ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS ancestor_localadmin_id,
    LAST_VALUE(CASE WHEN LOWER(TRIM(COALESCE(h[idx].subtype, ''))) IN ('region', 'macroregion') THEN h[idx].division_id END IGNORE NULLS)
        OVER (PARTITION BY leaf_id ORDER BY idx ASC ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS ancestor_region_id,
    LAST_VALUE(CASE WHEN LOWER(TRIM(COALESCE(h[idx].subtype, ''))) IN ('country', 'dependency') THEN h[idx].division_id END IGNORE NULLS)
        OVER (PARTITION BY leaf_id ORDER BY idx ASC ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS ancestor_country_id
FROM raw_h WHERE h[idx].division_id IS NOT NULL;

CREATE OR REPLACE TEMP TABLE tmp_hierarchy_links AS
SELECT step_id::VARCHAR AS child_id,
    FIRST(step_subtype) FILTER (WHERE step_subtype != '') AS step_subtype,
    FIRST(step_name) FILTER (WHERE step_name IS NOT NULL) AS step_name,
    FIRST(parent_id) FILTER (WHERE parent_id IS NOT NULL AND parent_id != step_id) AS parent_id,
    FIRST(parent_subtype) FILTER (WHERE parent_subtype IS NOT NULL AND parent_subtype != '') AS parent_subtype,
    FIRST(ancestor_locality_id) FILTER (WHERE ancestor_locality_id IS NOT NULL AND ancestor_locality_id != step_id) AS ancestor_locality_id,
    FIRST(ancestor_county_id) FILTER (WHERE ancestor_county_id IS NOT NULL AND ancestor_county_id != step_id) AS ancestor_county_id,
    FIRST(ancestor_localadmin_id) FILTER (WHERE ancestor_localadmin_id IS NOT NULL AND ancestor_localadmin_id != step_id) AS ancestor_localadmin_id,
    FIRST(ancestor_region_id) FILTER (WHERE ancestor_region_id IS NOT NULL AND ancestor_region_id != step_id) AS ancestor_region_id,
    FIRST(ancestor_country_id) FILTER (WHERE ancestor_country_id IS NOT NULL AND ancestor_country_id != step_id) AS ancestor_country_id,
    FIRST(leaf_country) FILTER (WHERE leaf_country IS NOT NULL) AS inferred_country,
    FIRST(leaf_region) FILTER (WHERE leaf_region IS NOT NULL) AS inferred_region,
    FIRST(leaf_geom_wgs84) FILTER (WHERE leaf_geom_wgs84 IS NOT NULL) AS synth_geom_wgs84
FROM tmp_hierarchy_chains GROUP BY 1;

CREATE OR REPLACE TEMP TABLE tmp_div_nodes AS
WITH direct_nodes AS (
    SELECT d.id AS division_id,
        COALESCE(NULLIF(TRIM(CAST(d.misc.parent_division_id AS VARCHAR)), ''),
            CASE WHEN d.misc.hierarchy IS NOT NULL AND len(d.misc.hierarchy) >= 2 THEN d.misc.hierarchy[len(d.misc.hierarchy) - 1].division_id ELSE NULL END
        ) AS parent_division_id,
        LOWER(TRIM(CAST(d.misc.subtype AS VARCHAR))) AS subtype, CAST(d.misc.admin_level AS INTEGER) AS admin_level,
        NULLIF(TRIM(CAST(d.misc.country AS VARCHAR)), '') AS country, NULLIF(TRIM(CAST(d.misc.region AS VARCHAR)), '') AS region,
        NULLIF(TRIM(CAST(d.misc.name AS VARCHAR)), '') AS name, NULLIF(TRIM(CAST(d.misc.name_fr AS VARCHAR)), '') AS name_fr,
        NULLIF(TRIM(CAST(d.misc.name_nl AS VARCHAR)), '') AS name_nl, d.geometry AS node_geom_wgs84
    FROM {div_expr} AS d
    WHERE d.id IN (SELECT r.id FROM tmp_toi_raw_divs AS r) OR d.id IN (SELECT a.division_id FROM tmp_div_areas AS a) OR d.id IN (SELECT hl.child_id FROM tmp_hierarchy_links AS hl)
),
country_nodes AS (
    SELECT division_id, ANY_VALUE(country) AS country FROM (
        SELECT division_id, country FROM direct_nodes WHERE subtype IN ('country', 'dependency') AND country IS NOT NULL
        UNION ALL
        SELECT division_id, NULLIF(TRIM(CAST(country AS VARCHAR)), '') AS country FROM tmp_div_areas WHERE LOWER(TRIM(COALESCE(subtype, ''))) IN ('country', 'dependency') AND NULLIF(TRIM(CAST(country AS VARCHAR)), '') IS NOT NULL
    ) GROUP BY 1
),
synth_nodes AS (
    SELECT hl.child_id AS division_id, hl.parent_id AS parent_division_id, hl.step_subtype AS subtype, NULL::INTEGER AS admin_level,
        COALESCE(anc_c.country, hl.inferred_country) AS country,
        CASE WHEN hl.step_subtype IN ('country', 'dependency') THEN NULL ELSE hl.inferred_region END AS region,
        hl.step_name AS name,
        CASE WHEN strpos(COALESCE(hl.step_name, ''), ' - ') > 0 THEN NULLIF(TRIM(split_part(hl.step_name, ' - ', 1)), '') ELSE hl.step_name END AS name_fr,
        CASE WHEN strpos(COALESCE(hl.step_name, ''), ' - ') > 0 THEN NULLIF(TRIM(split_part(hl.step_name, ' - ', 2)), '') ELSE hl.step_name END AS name_nl,
        hl.synth_geom_wgs84 AS node_geom_wgs84
    FROM tmp_hierarchy_links hl
    LEFT JOIN direct_nodes dn ON hl.child_id = dn.division_id
    LEFT JOIN country_nodes anc_c ON anc_c.division_id = COALESCE(hl.ancestor_country_id, CASE WHEN hl.step_subtype IN ('country', 'dependency') THEN hl.child_id ELSE hl.parent_id END)
    WHERE dn.division_id IS NULL
)
SELECT * FROM direct_nodes UNION ALL SELECT * FROM synth_nodes;
