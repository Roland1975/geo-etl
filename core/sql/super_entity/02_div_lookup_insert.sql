-- core/sql/super_entity/02_div_lookup_insert.sql
-- VERSION ID: 02
-- [REG-SUPER-01] Populates H3 Res 9 administrative division hierarchy lookup (L1..L5).

INSERT INTO tmp_div_lookup
SELECT
    h3_cell::BIGINT,
    {{
        'country': FIRST(COALESCE(name_fr, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 1),
        'region_fr': FIRST(COALESCE(name_fr, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 2),
        'region_nl': FIRST(COALESCE(name_nl, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 2),
        'admin_fr': FIRST(COALESCE(name_fr, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 3),
        'admin_nl': FIRST(COALESCE(name_nl, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 3),
        'locality_fr': COALESCE(
            FIRST(COALESCE(name_fr, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 4),
            FIRST(COALESCE(name_fr, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 3),
            FIRST(COALESCE(name_fr, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 2),
            FIRST(COALESCE(name_fr, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 1)
        ),
        'locality_nl': COALESCE(
            FIRST(COALESCE(name_nl, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 4),
            FIRST(COALESCE(name_nl, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 3),
            FIRST(COALESCE(name_nl, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 2),
            FIRST(COALESCE(name_nl, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 1)
        ),
        'neighborhood_fr': FIRST(COALESCE(name_fr, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 5),
        'neighborhood_nl': FIRST(COALESCE(name_nl, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 5)
    }}
FROM {div_bridge_expr}
WHERE h3_cell IS NOT NULL
GROUP BY h3_cell;