-- core/sql/build_division_store/02_merged_filtered_view.sql
-- VERSION ID: 01
-- [REG-DL-01] Merges division_area polygons and division nodes into 5 hierarchical levels.

CREATE OR REPLACE TEMP VIEW v_div_filtered AS
WITH merged AS (
    SELECT
        COALESCE(a.division_id, n.division_id) AS division_id,
        COALESCE(n.parent_division_id, hl.parent_id) AS parent_division_id,
        COALESCE(NULLIF(a.subtype, ''), n.subtype) AS subtype,
        COALESCE(a.admin_level, n.admin_level) AS admin_level,
        COALESCE(NULLIF(a.country, ''), n.country) AS country,
        COALESCE(NULLIF(a.region, ''), n.region) AS region,
        COALESCE(NULLIF(a.name, ''), n.name) AS name,
        COALESCE(NULLIF(a.name_fr, ''), n.name_fr, NULLIF(a.name, ''), n.name) AS name_fr,
        COALESCE(NULLIF(a.name_nl, ''), n.name_nl, NULLIF(a.name, ''), n.name) AS name_nl,
        a.area_geom_wgs84,
        n.node_geom_wgs84,
        COALESCE(a.area_geom_wgs84, n.node_geom_wgs84) AS eff_geom_wgs84,
        CASE
            WHEN COALESCE(NULLIF(a.subtype, ''), n.subtype) IN ('country', 'dependency') THEN 1
            WHEN COALESCE(NULLIF(a.subtype, ''), n.subtype) IN ('region', 'macroregion') THEN 2
            WHEN COALESCE(NULLIF(a.subtype, ''), n.subtype) IN ('county', 'localadmin', 'macrocounty') THEN 3
            WHEN COALESCE(NULLIF(a.subtype, ''), n.subtype) IN ('locality', 'borough') THEN 4
            WHEN COALESCE(NULLIF(a.subtype, ''), n.subtype) IN ('neighborhood', 'microhood', 'macrohood') THEN 5
            ELSE 0
        END AS hierarchy_level
    FROM tmp_div_areas a
    FULL OUTER JOIN tmp_div_nodes n ON a.division_id = n.division_id
    LEFT JOIN tmp_hierarchy_links hl ON COALESCE(a.division_id, n.division_id) = hl.child_id
)
SELECT *
FROM merged
WHERE hierarchy_level BETWEEN 1 AND 5 AND eff_geom_wgs84 IS NOT NULL;
