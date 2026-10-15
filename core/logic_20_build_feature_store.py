# core/logic_20_build_feature_store.py
# VERSION ID: 10

import duckdb
import time
import logging
from typing import List, Optional, Dict, Any, Callable

from core.base_processor import BaseMapReduceProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils_execution import log_perf

logger = logging.getLogger(__name__)


class FeatureStoreProcessor(BaseMapReduceProcessor):
    """
    [GLOBAL-ARC-12] & [GLOBAL-ARC-31] Dynamic Feature Processing engine for Spatial Feature Store
    inheriting BaseMapReduceProcessor.
    [REG-H3-SCH-02] & [GLOBAL-ARC-45] Strict Flat Relational Schema across H3 resolutions [8, 9, 10].
    [GLOBAL-ARC-42] Supports concurrent multi-resolution generation via ThreadPoolExecutor.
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
            empty_cols = [f"NULL::{dtype} AS {col}" for col, dtype in contract.items()]
            active_conn.execute(f"CREATE TABLE {output_table_name} AS SELECT {', '.join(empty_cols)} WHERE 1=0")
            return

        h3_col = f"h3_res{resolution}"

        # 1. Unify and Unnest all sources dynamically, unpacking siblings_ids [REG-FLT-DEDUP-01]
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

        # 2. Direct Vertical Output [GLOBAL-ARC-45] (No GROUP BY, No Arrays)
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

    def process_resolutions_concurrently(
        self,
        resolutions: List[int],
        worker_fn: Callable[[List[int], int], None]
    ) -> None:
        """
        [GLOBAL-ARC-42] Executes multi-resolution Feature Store builds concurrently across isolated DuckDB workers.
        """
        if "global.cpu_max_workers" in self.config:
            cpu_workers = int(self.config["global.cpu_max_workers"])
        else:
            cpu_workers = int(self.config["global.max_threads"])

        batches = [[int(r)] for r in resolutions]
        max_workers = max(1, min(len(batches), cpu_workers))
        self.run_thread_pool(worker_fn, batches, max_workers=max_workers)