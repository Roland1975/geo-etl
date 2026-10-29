# core/logic_build_feature_store.py
# VERSION ID: 20

import logging
import time
from typing import Any, Dict, List, Optional
import duckdb

from core.base_processor import BaseMapReduceProcessor
from core.mixins.mixin_semantic_filter import SemanticFilterIntrospectionMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import log_perf

logger = logging.getLogger(__name__)


class FeatureStoreProcessor(SemanticFilterIntrospectionMixin, BaseMapReduceProcessor):
    """
    [GLOBAL-ARC-12], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-45], [REG-H3-SCH-02] & [REG-SUPER-01]
    Dynamic Feature Processing engine for Spatial Feature Store inheriting
    SemanticFilterIntrospectionMixin and BaseMapReduceProcessor.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=False)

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
                sec_arr_expr = (
                    "CASE WHEN theme = 'transit' AND type = 'stop' AND strpos(COALESCE(secondary_cat, ''), ',') > 0 "
                    "THEN str_split(secondary_cat, ',') ELSE [COALESCE(secondary_cat, '<NULL>')]::VARCHAR[] END"
                )
                union_queries.append(f"""
                    SELECT h_cell::BIGINT AS h3_index, (entity_id || '_' || printf('%x', h_cell) || '_1')::VARCHAR AS id,
                           entity_id::VARCHAR AS entity_id, theme::VARCHAR AS theme, type::VARCHAR AS type,
                           has_name::BOOLEAN AS has_name, primary_cat::VARCHAR AS primary_cat, unnest(sec_cats)::VARCHAR AS secondary_cat
                    FROM (
                        SELECT unnest({h3_col})::BIGINT AS h_cell, entity_id, theme, type, {has_name_expr} AS has_name,
                               COALESCE(primary_cat, '<NULL>') AS primary_cat, {sec_arr_expr} AS sec_cats
                        FROM {tbl} WHERE {h3_col} IS NOT NULL AND len({h3_col}) > 0 AND entity_role != 'LAND_USE_ABSORBED'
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