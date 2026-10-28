# core/logic_build_feature_store.py
# VERSION ID: 18

import time
import logging
from typing import List, Optional, Dict, Any, Tuple
import duckdb

from core.base_processor import BaseMapReduceProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils_execution import log_perf
from steps.utils_audit_txt import get_top_level_struct_keys

logger = logging.getLogger(__name__)


class FeatureStoreProcessor(BaseMapReduceProcessor):
    """
    [GLOBAL-ARC-12], [GLOBAL-ARC-25] & [GLOBAL-ARC-31] Dynamic Feature Processing engine for Spatial Feature Store
    inheriting BaseMapReduceProcessor.
    [REG-H3-SCH-02], [REG-SUPER-01] & [GLOBAL-ARC-45] Strict Flat Relational Schema across H3 resolutions [8, 9, 10]
    propagating (h3_index, id, entity_id, theme, type, has_name, primary_cat, secondary_cat),
    reading consolidated non-absorbed entities from super_entities_atomic (when present) and unpacking multimodal stops.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=False)

    def _resolve_semantic_expressions(
        self,
        active_conn: duckdb.DuckDBPyConnection,
        tbl: str,
        cols: List[str]
    ) -> Tuple[str, str]:
        if "misc" not in cols:
            return "'<NULL>'", "'<NULL>'"

        try:
            res_type = active_conn.execute(
                f"SELECT column_type FROM (DESCRIBE SELECT * FROM {tbl}) WHERE column_name = 'misc'"
            ).fetchone()
            struct_keys = set(get_top_level_struct_keys(str(res_type[0]))) if res_type else set()
        except duckdb.Error:
            struct_keys = set()

        schema_key = ""
        try:
            sample = active_conn.execute(f"SELECT theme, type FROM {tbl} LIMIT 1").fetchone()
            if sample and sample[0] and sample[1]:
                schema_key = f"{sample[0]}_{sample[1]}"
        except duckdb.Error:
            schema_key = ""

        if not schema_key:
            return "'<NULL>'", "'<NULL>'"

        cfg_dims = self.config["global.cube_theme_dimensions"]
        if not isinstance(cfg_dims, dict) or schema_key not in cfg_dims or len(cfg_dims[schema_key]) < 2:
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing or invalid dimension pair for '{schema_key}' in 'global.cube_theme_dimensions'."
            )

        prim_key = str(cfg_dims[schema_key][0]).replace("misc.", "")
        sec_key = str(cfg_dims[schema_key][1]).replace("misc.", "")

        prim_expr = (
            f"COALESCE(CAST(misc.\"{prim_key}\" AS VARCHAR), '<NULL>')"
            if prim_key in struct_keys
            else "'<NULL>'"
        )

        if schema_key == "transit_stop" and "route_types" in struct_keys:
            fallback_rt = (
                "COALESCE(CAST(misc.\"route_type\" AS VARCHAR), 'stop_bus')"
                if "route_type" in struct_keys
                else "'stop_bus'"
            )
            sec_expr = (
                f"unnest(CASE WHEN misc.\"route_types\" IS NOT NULL AND len(misc.\"route_types\") > 0 "
                f"THEN misc.\"route_types\" ELSE [{fallback_rt}]::VARCHAR[] END)"
            )
        elif schema_key == "transit_route" and "route_type" in struct_keys:
            sec_expr = """
                CASE CAST(misc."route_type" AS VARCHAR)
                    WHEN '0' THEN 'route_tram'
                    WHEN '1' THEN 'route_metro'
                    WHEN '2' THEN 'route_rail'
                    WHEN '3' THEN 'route_bus'
                    ELSE COALESCE(CAST(misc."route_type" AS VARCHAR), 'route_bus')
                END
            """
        elif sec_key in struct_keys:
            sec_expr = f"COALESCE(CAST(misc.\"{sec_key}\" AS VARCHAR), '<NULL>')"
        elif "class" in struct_keys:
            sec_expr = "COALESCE(CAST(misc.\"class\" AS VARCHAR), '<NULL>')"
        elif "category" in struct_keys:
            sec_expr = "COALESCE(CAST(misc.\"category\" AS VARCHAR), '<NULL>')"
        else:
            sec_expr = "'<NULL>'"

        return prim_expr, sec_expr

    def process_feature_store(
        self,
        source_tables: List[str],
        output_table_name: str,
        resolution: int,
        target_conn: Optional[duckdb.DuckDBPyConnection] = None
    ) -> None:
        active_conn = target_conn if target_conn is not None else self.conn
        context_id = f"feature_store_build_res{resolution}"
        t0 = time.time()
        contract = ParquetContractValidator.get_node_schema_contract()

        if not source_tables:
            logger.warning("[GLOBAL-ARC-14] No source tables provided. Triggering empty state logic.")
            self.create_empty_contract_relation(output_table_name, contract, is_view=False, target_conn=active_conn)
            return

        h3_col = f"h3_res{resolution}"
        active_res = int(self.config["global.active_h3_resolution"])
        union_queries = []

        for tbl in source_tables:
            cols = self.get_relation_columns(tbl, target_conn=active_conn)
            if not cols:
                continue

            has_name_expr = "COALESCE(has_name, FALSE)::BOOLEAN" if "has_name" in cols else "FALSE::BOOLEAN"

            if "entity_role" in cols and "primary_cat" in cols and "secondary_cat" in cols:
                if h3_col not in cols:
                    continue
                sec_super_expr = (
                    "unnest(CASE WHEN theme = 'transit' AND type = 'stop' AND strpos(COALESCE(secondary_cat, ''), ',') > 0 "
                    "THEN str_split(secondary_cat, ',') ELSE [COALESCE(secondary_cat, '<NULL>')]::VARCHAR[] END)"
                )
                union_queries.append(f"""
                    SELECT
                        h_cell::BIGINT AS h3_index,
                        (entity_id || '_' || printf('%x', h_cell) || '_1')::VARCHAR AS id,
                        entity_id::VARCHAR AS entity_id,
                        theme::VARCHAR AS theme,
                        type::VARCHAR AS type,
                        has_name::BOOLEAN AS has_name,
                        primary_cat::VARCHAR AS primary_cat,
                        sec_cat::VARCHAR AS secondary_cat
                    FROM (
                        SELECT
                            unnest({h3_col})::BIGINT AS h_cell,
                            entity_id,
                            theme,
                            type,
                            {has_name_expr} AS has_name,
                            COALESCE(primary_cat, '<NULL>') AS primary_cat,
                            {sec_super_expr} AS sec_cat
                        FROM {tbl}
                        WHERE {h3_col} IS NOT NULL AND len({h3_col}) > 0
                          AND entity_role != 'LAND_USE_ABSORBED'
                    )
                """)
                continue

            base_entity_col = self.resolve_entity_id_expr(tbl, cols=cols, target_conn=active_conn)
            entity_id_expr = (
                f"unnest(list_concat([{base_entity_col}], COALESCE(siblings_ids, []::VARCHAR[])))"
                if "siblings_ids" in cols else base_entity_col
            )
            if "h3_cell" in cols and resolution == active_res:
                h3_array_expr, h3_filter = "[h3_cell]", "h3_cell IS NOT NULL"
            elif h3_col in cols:
                h3_array_expr, h3_filter = h3_col, f"{h3_col} IS NOT NULL"
            elif "h3_cell" in cols:
                h3_array_expr, h3_filter = "[h3_cell]", "h3_cell IS NOT NULL"
            else:
                continue

            prim_expr, sec_expr = self._resolve_semantic_expressions(active_conn, tbl, cols)
            union_queries.append(f"""
                SELECT unnest(h3_array)::BIGINT AS h3_index, frag_id::VARCHAR AS id, entity_id::VARCHAR AS entity_id,
                       theme::VARCHAR AS theme, type::VARCHAR AS type, has_name::BOOLEAN AS has_name,
                       primary_cat::VARCHAR AS primary_cat, secondary_cat::VARCHAR AS secondary_cat
                FROM (
                    SELECT id AS frag_id, {entity_id_expr} AS entity_id, theme, type, {has_name_expr} AS has_name,
                           {prim_expr} AS primary_cat, {sec_expr} AS secondary_cat, {h3_array_expr} AS h3_array
                    FROM {tbl} WHERE {h3_filter}
                )
            """)

        if not union_queries:
            self.create_empty_contract_relation(output_table_name, contract, is_view=False, target_conn=active_conn)
            return

        active_conn.execute(f"""
            CREATE TABLE {output_table_name} AS
            SELECT h3_index::BIGINT AS h3_index, id::VARCHAR AS id, entity_id::VARCHAR AS entity_id,
                   theme::VARCHAR AS theme, type::VARCHAR AS type, has_name::BOOLEAN AS has_name,
                   primary_cat::VARCHAR AS primary_cat, secondary_cat::VARCHAR AS secondary_cat
            FROM ({" UNION ALL ".join(union_queries)}) WHERE h3_index IS NOT NULL
            ORDER BY h3_index, theme, type, entity_id
        """)
        log_perf(f"1. Flat EQUI-JOIN Aggregation (Res {resolution})", t0, context_id, conn=active_conn)