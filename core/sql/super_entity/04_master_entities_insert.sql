-- core/sql/super_entity/04_master_entities_insert.sql
-- VERSION ID: 01
-- [REG-SUPER-01] Reconstitutes canonical master entities per schema_key into tmp_master_entities.

INSERT INTO tmp_master_entities
WITH agg AS (
    SELECT
        {eid_expr}::VARCHAR AS entity_id,
        '{role}' AS entity_role,
        FIRST(theme) AS theme,
        FIRST(type) AS type,
        {hn_expr} AS has_name,
        {p_expr} AS p_cat,
        {s_expr} AS s_cat,
        {nm} AS name,
        {nm_fr} AS name_fr,
        {nm_nl} AS name_nl,
        {st_fr} AS street_fr,
        {st_nl} AS street_nl,
        {num_expr} AS house_number,
        {unit_expr} AS unit,
        {pc_expr} AS postcode,
        ST_Multi(ST_Union_Agg(geometry))::GEOMETRY('EPSG:3812') AS geometry,
        {c9_e} AS h3_cell,
        {r8_e} AS h3_res8,
        {r9_e} AS h3_res9,
        {r10_e} AS h3_res10
    FROM {tbl}
    WHERE geometry IS NOT NULL
    GROUP BY 1
)
SELECT
    entity_id, entity_role, theme, type, has_name, p_cat, s_cat, {dom_case_sql},
    name, name_fr, name_nl, street_fr, street_nl,
    norm_lex(street_fr), norm_lex(street_nl), norm_lex(name_fr), norm_lex(name_nl),
    house_number, unit, postcode, geometry,
    ST_XMin(geometry), ST_XMax(geometry), ST_YMin(geometry), ST_YMax(geometry),
    h3_cell, h3_res8, h3_res9, h3_res10
FROM agg;