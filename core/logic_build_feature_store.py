# core/logic_build_feature_store.py
# VERSION ID: 12

import duckdb
import time
import logging
from typing import List, Optional, Dict, Any

from core.base_processor import BaseMapReduceProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils_execution import log_perf

logger = logging.getLogger(__name__)


class FeatureStoreProcessor(BaseMapReduceProcessor):
    """
    [GLOBAL-ARC-12] & [GLOBAL-ARC-31] Dynamic Feature Processing engine for Spatial Feature Store
    inheriting BaseMapReduceProcessor.
    [REG-H3-SCH-02] & [GLOBAL-ARC-45] Strict Flat Relational Schema across H3 resolutions [8, 9, 10].
    [GLOBAL-ARC-42] Supports concurrent multi-resolution generation via BaseMapReduceProcessor.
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

        if not source_tables:
            logger.warning("[GLOBAL-ARC-14] No source tables provided. Triggering empty state logic.")
            contract = ParquetContractValidator.get_node_schema_contract()
            self.create_empty_contract_relation(
                output_table_name,
                contract,
                is_view=False,
                target_conn=active_conn
            )
            return

        h3_col = f"h3_res{resolution}"

        union_queries = []
        for tbl in source_tables:
            try:
                desc = active_conn.execute(f"DESCRIBE SELECT * FROM {tbl}").fetchall()
                cols = [r[0] for r in desc]
                has_siblings = "siblings_ids" in cols
            except duckdb.BinderException:
                has_siblings = False

            if has_siblings:
                id_expr = "unnest(list_concat([id], COALESCE(siblings_ids, []::VARCHAR[])))"
            else:
                id_expr = "id"

            union_queries.append(f"""
                SELECT entity_id, theme, type, unnest(h3_array) AS h3_index
                FROM (
                    SELECT {id_expr} AS entity_id, theme, type, {h3_col} AS h3_array
                    FROM {tbl}
                    WHERE {h3_col} IS NOT NULL
                )
            """)

        unified_sql = " UNION ALL ".join(union_queries)

        aggregation_sql = f"""
            CREATE TABLE {output_table_name} AS
            SELECT
                h3_index,
                entity_id,
                theme,
                type
            FROM (
                {unified_sql}
            )
            WHERE h3_index IS NOT NULL
            ORDER BY h3_index
        """
        active_conn.execute(aggregation_sql)
        log_perf(f"1. Flat EQUI-JOIN Aggregation (Res {resolution})", t0, context_id, conn=active_conn)