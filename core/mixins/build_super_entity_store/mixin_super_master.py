# core/mixins/build_super_entity_store/mixin_super_master.py
# VERSION ID: 02

from typing import Any, Dict, List, Tuple

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.mixins.base_processor import SchemaIntrospectionMixin
from core.mixins.build_super_entity_store.mixin_super_sql_helpers import (
    _first_misc_str,
    _split_lang_sql,
)
from core.utils.utils_super_entity import ROLE_MAP


class SuperEntityMasterMixin(SchemaIntrospectionMixin):
    """[REG-SUPER-01] & [GLOBAL-ARC-31] Reconstitutes 8-theme canonical master entities[cite: 1]."""
    config: Dict[str, Any]

    def _build_h3_agg_exprs(self, cols: List[str]) -> Tuple[str, str, str, str]:
        r8_e = (
            "list_sort(list_distinct(flatten(list(COALESCE(h3_res8, []::BIGINT[])))))"
            if "h3_res8" in cols else "[]::BIGINT[]"
        )
        r9_e = (
            "list_sort(list_distinct(flatten(list(COALESCE(h3_res9, []::BIGINT[])))))"
            if "h3_res9" in cols
            else (
                "list_sort(list_distinct(list(h3_cell)))"
                if "h3_cell" in cols else "[]::BIGINT[]"
            )
        )
        r10_e = (
            "list_sort(list_distinct(flatten(list(COALESCE(h3_res10, []::BIGINT[])))))"
            if "h3_res10" in cols else "[]::BIGINT[]"
        )
        c9_e = (
            f"COALESCE(FIRST(NULLIF(h3_cell, 0)), ({r9_e})[1], 0)::BIGINT"
            if "h3_cell" in cols
            else f"COALESCE(({r9_e})[1], 0)::BIGINT"
        )
        return c9_e, r8_e, r9_e, r10_e

    def _populate_master_entities(self, flt_tables: Dict[str, str], dom_case_sql: str) -> int:
        self.conn.execute("""
            CREATE OR REPLACE TEMP TABLE tmp_master_entities (
                entity_id VARCHAR, entity_role VARCHAR, theme VARCHAR, type VARCHAR, has_name BOOLEAN,
                primary_cat VARCHAR, secondary_cat VARCHAR, semantic_domain VARCHAR,
                name VARCHAR, name_fr VARCHAR, name_nl VARCHAR, street_fr VARCHAR, street_nl VARCHAR,
                street_norm_fr VARCHAR, street_norm_nl VARCHAR, name_norm_fr VARCHAR, name_norm_nl VARCHAR,
                house_number VARCHAR, unit VARCHAR, postcode VARCHAR, geometry GEOMETRY('EPSG:3812'),
                xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE,
                h3_cell BIGINT, h3_res8 BIGINT[], h3_res9 BIGINT[], h3_res10 BIGINT[]
            )
        """)
        theme_dims = self.config["global.cube_theme_dimensions"]
        for schema_key, role in ROLE_MAP.items():
            if schema_key not in flt_tables:
                continue
            tbl = flt_tables[schema_key]
            cols = self.get_relation_columns(tbl)
            if not cols or "geometry" not in cols:
                continue
            res_t = (
                self.conn.execute(f"DESCRIBE SELECT misc FROM {tbl}").fetchone()
                if "misc" in cols
                else None
            )
            s_keys = set(get_top_level_struct_keys(str(res_t[1]))) if res_t else set()
            eid_expr = self.resolve_entity_id_expr(tbl, cols=cols)
            hn_expr = "BOOL_OR(COALESCE(has_name, FALSE))" if "has_name" in cols else "FALSE"
            p_k = str(theme_dims[schema_key][0]).replace("misc.", "")
            s_k = str(theme_dims[schema_key][1]).replace("misc.", "")
            p_expr = f"COALESCE({_first_misc_str(p_k, s_keys)}, '<NULL>')"
            if schema_key == "transit_stop" and "route_types" in s_keys:
                s_expr = "COALESCE(array_to_string(FIRST(misc.route_types), ','), FIRST(CAST(misc.route_type AS VARCHAR)), 'stop_bus')"
            elif schema_key == "transit_route" and "route_type" in s_keys:
                s_expr = "CASE FIRST(CAST(misc.route_type AS VARCHAR)) WHEN '0' THEN 'route_tram' WHEN '1' THEN 'route_metro' WHEN '2' THEN 'route_rail' WHEN '3' THEN 'route_bus' ELSE COALESCE(NULLIF(TRIM(FIRST(CAST(misc.route_type AS VARCHAR))), ''), 'route_bus') END"
            else:
                s_expr = f"COALESCE({_first_misc_str(s_k, s_keys)}, '<NULL>')"
            nm = _first_misc_str("name", s_keys)
            nm_fr = f"COALESCE({_first_misc_str('name_fr', s_keys)}, {_split_lang_sql(nm, 1)})"
            nm_nl = f"COALESCE({_first_misc_str('name_nl', s_keys)}, {_split_lang_sql(nm, 2)})"
            raw_st = _first_misc_str("street", s_keys)
            st_fr = f"COALESCE({_first_misc_str('street_fr', s_keys)}, {_split_lang_sql(raw_st, 1)})"
            st_nl = f"COALESCE({_first_misc_str('street_nl', s_keys)}, {_split_lang_sql(raw_st, 2)})"
            if schema_key == "places_place" and "street" in s_keys:
                num_expr = f"COALESCE(NULLIF(regexp_extract(COALESCE({raw_st}, ''), '^\\s*([0-9]+[A-Za-z]?)\\s+', 1), ''), NULLIF(regexp_extract(COALESCE({raw_st}, ''), '[\\s,]+([0-9]+[A-Za-z]?)\\s*$', 1), ''))"
                st_fr = f"NULLIF(TRIM(regexp_replace(regexp_replace(COALESCE({st_fr}, ''), '^\\s*[0-9]+[A-Za-z]?\\s+', ''), '[\\s,]+[0-9]+[A-Za-z]?\\s*$', '')), '')"
                st_nl = f"NULLIF(TRIM(regexp_replace(regexp_replace(COALESCE({st_nl}, ''), '^\\s*[0-9]+[A-Za-z]?\\s+', ''), '[\\s,]+[0-9]+[A-Za-z]?\\s*$', '')), '')"
            else:
                num_expr = _first_misc_str("number", s_keys)
            unit_expr = _first_misc_str("unit", s_keys)
            pc_expr = (
                "NULLIF(regexp_replace(COALESCE(FIRST(CAST(misc.postcode AS VARCHAR)), ''), '^[A-Za-z\\-\\s]+', ''), '')"
                if "postcode" in s_keys
                else "NULL::VARCHAR"
            )
            c9_e, r8_e, r9_e, r10_e = self._build_h3_agg_exprs(cols)
            self.conn.execute(f"""
                INSERT INTO tmp_master_entities
                WITH agg AS (
                    SELECT {eid_expr}::VARCHAR AS entity_id, '{role}' AS entity_role, FIRST(theme) AS theme, FIRST(type) AS type,
                           {hn_expr} AS has_name, {p_expr} AS p_cat, {s_expr} AS s_cat, {nm} AS name, {nm_fr} AS name_fr, {nm_nl} AS name_nl,
                           {st_fr} AS street_fr, {st_nl} AS street_nl, {num_expr} AS house_number, {unit_expr} AS unit, {pc_expr} AS postcode,
                           ST_Multi(ST_Union_Agg(geometry))::GEOMETRY('EPSG:3812') AS geometry, {c9_e} AS h3_cell, {r8_e} AS h3_res8, {r9_e} AS h3_res9, {r10_e} AS h3_res10
                    FROM {tbl} WHERE geometry IS NOT NULL GROUP BY 1
                )
                SELECT entity_id, entity_role, theme, type, has_name, p_cat, s_cat, {dom_case_sql},
                       name, name_fr, name_nl, street_fr, street_nl, norm_lex(street_fr), norm_lex(street_nl), norm_lex(name_fr), norm_lex(name_nl),
                       house_number, unit, postcode, geometry, ST_XMin(geometry), ST_XMax(geometry), ST_YMin(geometry), ST_YMax(geometry),
                       h3_cell, h3_res8, h3_res9, h3_res10
                FROM agg
            """)
        cnt = self.conn.execute("SELECT COUNT(*) FROM tmp_master_entities").fetchone()
        return int(cnt[0]) if cnt else 0