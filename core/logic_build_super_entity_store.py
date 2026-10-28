# core/logic_build_super_entity_store.py
# VERSION ID: 07

import time
import logging
from pathlib import Path
from typing import Any, Dict, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils_execution import log_perf
from core.utils_super_entity import ROLE_MAP, build_div_and_topo_lookups, register_lexical_macros
from steps.utils_audit_txt import get_top_level_struct_keys

logger = logging.getLogger(__name__)

__all__ = ["ROLE_MAP", "SuperEntityStoreProcessor"]


class SuperEntityStoreProcessor(BaseProcessor):
    """
    [REG-SUPER-01], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31] & [GLOBAL-ARC-36]
    Dual-Table C++ DuckDB SuperEntity & SuperPOI Consolidation Engine across all 8 active themes.
    Pre-computes Res 9 Road <-> Transit <-> Building topological flags (`topo_flags`).
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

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
            res_t = self.conn.execute(f"DESCRIBE SELECT misc FROM {tbl}").fetchone() if "misc" in cols else None
            s_keys = set(get_top_level_struct_keys(str(res_t[1]))) if res_t else set()
            eid_expr = self.resolve_entity_id_expr(tbl, cols=cols)
            hn_expr = "BOOL_OR(COALESCE(has_name, FALSE))" if "has_name" in cols else "FALSE"
            p_key, s_key = str(theme_dims[schema_key][0]).replace("misc.", ""), str(theme_dims[schema_key][1]).replace("misc.", "")
            p_expr = f"COALESCE(NULLIF(TRIM(FIRST(CAST(misc.\"{p_key}\" AS VARCHAR))), ''), '<NULL>')" if p_key in s_keys else "'<NULL>'"
            if schema_key == "transit_stop" and "route_types" in s_keys:
                s_expr = "COALESCE(array_to_string(FIRST(misc.route_types), ','), FIRST(CAST(misc.route_type AS VARCHAR)), 'stop_bus')"
            elif schema_key == "transit_route" and "route_type" in s_keys:
                s_expr = "CASE FIRST(CAST(misc.route_type AS VARCHAR)) WHEN '0' THEN 'route_tram' WHEN '1' THEN 'route_metro' WHEN '2' THEN 'route_rail' WHEN '3' THEN 'route_bus' ELSE COALESCE(NULLIF(TRIM(FIRST(CAST(misc.route_type AS VARCHAR))), ''), 'route_bus') END"
            else:
                s_expr = f"COALESCE(NULLIF(TRIM(FIRST(CAST(misc.\"{s_key}\" AS VARCHAR))), ''), '<NULL>')" if s_key in s_keys else "'<NULL>'"
            nm = "NULLIF(TRIM(FIRST(CAST(misc.name AS VARCHAR))), '')" if "name" in s_keys else "NULL::VARCHAR"
            nm_fr = f"COALESCE({'NULLIF(TRIM(FIRST(CAST(misc.name_fr AS VARCHAR))), ' + repr('') + '),' if 'name_fr' in s_keys else ''} CASE WHEN strpos(COALESCE({nm}, ''), ' - ') > 0 THEN TRIM(split_part({nm}, ' - ', 1)) ELSE {nm} END)"
            nm_nl = f"COALESCE({'NULLIF(TRIM(FIRST(CAST(misc.name_nl AS VARCHAR))), ' + repr('') + '),' if 'name_nl' in s_keys else ''} CASE WHEN strpos(COALESCE({nm}, ''), ' - ') > 0 THEN TRIM(split_part({nm}, ' - ', 2)) ELSE {nm} END)"
            raw_st = "NULLIF(TRIM(FIRST(CAST(misc.street AS VARCHAR))), '')" if "street" in s_keys else "NULL::VARCHAR"
            st_fr = f"COALESCE({'NULLIF(TRIM(FIRST(CAST(misc.street_fr AS VARCHAR))), ' + repr('') + '),' if 'street_fr' in s_keys else ''} CASE WHEN strpos(COALESCE({raw_st}, ''), ' - ') > 0 THEN TRIM(split_part({raw_st}, ' - ', 1)) ELSE {raw_st} END)"
            st_nl = f"COALESCE({'NULLIF(TRIM(FIRST(CAST(misc.street_nl AS VARCHAR))), ' + repr('') + '),' if 'street_nl' in s_keys else ''} CASE WHEN strpos(COALESCE({raw_st}, ''), ' - ') > 0 THEN TRIM(split_part({raw_st}, ' - ', 2)) ELSE {raw_st} END)"
            if schema_key == "places_place" and "street" in s_keys:
                num_expr = f"COALESCE(NULLIF(regexp_extract(COALESCE({raw_st}, ''), '^\\s*([0-9]+[A-Za-z]?)\\s+', 1), ''), NULLIF(regexp_extract(COALESCE({raw_st}, ''), '[\\s,]+([0-9]+[A-Za-z]?)\\s*$', 1), ''))"
                st_fr = f"NULLIF(TRIM(regexp_replace(regexp_replace(COALESCE({st_fr}, ''), '^\\s*[0-9]+[A-Za-z]?\\s+', ''), '[\\s,]+[0-9]+[A-Za-z]?\\s*$', '')), '')"
                st_nl = f"NULLIF(TRIM(regexp_replace(regexp_replace(COALESCE({st_nl}, ''), '^\\s*[0-9]+[A-Za-z]?\\s+', ''), '[\\s,]+[0-9]+[A-Za-z]?\\s*$', '')), '')"
            else:
                num_expr = "NULLIF(TRIM(FIRST(CAST(misc.number AS VARCHAR))), '')" if "number" in s_keys else "NULL::VARCHAR"
            unit_expr = "NULLIF(TRIM(FIRST(CAST(misc.unit AS VARCHAR))), '')" if "unit" in s_keys else "NULL::VARCHAR"
            pc_expr = "NULLIF(regexp_replace(COALESCE(FIRST(CAST(misc.postcode AS VARCHAR)), ''), '^[A-Za-z\\-\\s]+', ''), '')" if "postcode" in s_keys else "NULL::VARCHAR"
            r8_e = "list_sort(list_distinct(flatten(list(COALESCE(h3_res8, []::BIGINT[])))))" if "h3_res8" in cols else "[]::BIGINT[]"
            r9_e = "list_sort(list_distinct(flatten(list(COALESCE(h3_res9, []::BIGINT[])))))" if "h3_res9" in cols else ("list_sort(list_distinct(list(h3_cell)))" if "h3_cell" in cols else "[]::BIGINT[]")
            r10_e = "list_sort(list_distinct(flatten(list(COALESCE(h3_res10, []::BIGINT[])))))" if "h3_res10" in cols else "[]::BIGINT[]"
            c9_e = f"COALESCE(FIRST(NULLIF(h3_cell, 0)), ({r9_e})[1], 0)::BIGINT" if "h3_cell" in cols else f"COALESCE(({r9_e})[1], 0)::BIGINT"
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

    def process_super_entities(
        self, flt_tables: Dict[str, str], div_bridge_expr: Optional[str], topo_store_expr: Optional[str],
        out_atomic_table: str, out_sites_table: str
    ) -> None:
        t0 = time.time()
        radii = self.config["build_super_entity_store.matching_radii_m"]
        weights = self.config["build_super_entity_store.scoring_weights"]
        lex_threshold = float(self.config["build_super_entity_store.lexical_similarity_threshold"])
        hosting_cats = [str(c) for c in self.config["build_super_entity_store.semantic_hosting_categories"]]
        dom_case_sql = register_lexical_macros(self.conn, self.config)
        build_div_and_topo_lookups(self, div_bridge_expr, topo_store_expr, flt_tables if isinstance(flt_tables, dict) else {})
        if self._populate_master_entities(flt_tables, dom_case_sql) == 0:
            logger.warning("[GLOBAL-ARC-14] Empty state detected for build_super_entity_store.")
            self.create_empty_contract_relation(out_atomic_table, ParquetContractValidator.get_super_entities_atomic_contract(), is_view=False)
            self.create_empty_contract_relation(out_sites_table, ParquetContractValidator.get_super_sites_consolidated_contract(), is_view=False)
            return
        self.conn.execute(Path("core/sql/build_super_entity_store_matching.sql").read_text(encoding="utf-8").format(
            pass2_bld_m=float(radii["pass2_meta_building_m"]),
            pass2_lu_m=float(radii["pass2_meta_land_use_m"]),
            pass3_prox_m=float(radii["pass3_strict_proximity_m"]),
            pass1_tol_m=float(weights["pass1_containment_tol_m"]),
            pass1_min_score=float(weights["pass1_min_score"]),
            pass3_min_score=float(weights["pass3_min_score"]),
            domain_match_score=float(weights["domain_match_score"]),
            hosting_compat_score=float(weights["hosting_compat_score"]),
            house_number_bonus=float(weights["house_number_bonus"]),
            lex_threshold=lex_threshold,
            hosting_cats_sql=", ".join(f"'{c}'" for c in hosting_cats) if hosting_cats else "''"
        ))
        self.conn.execute(Path("core/sql/build_super_entity_store_atomic.sql").read_text(encoding="utf-8").format(out_atomic_table=out_atomic_table))
        self.conn.execute(Path("core/sql/build_super_entity_store_sites.sql").read_text(encoding="utf-8").format(out_sites_table=out_sites_table))
        log_perf("1. Dual-Table SuperEntity & SuperPOI Consolidation", t0, "build_super_entity_store", conn=self.conn)