# core/logic_20_build_feature_store.py
# VERSION ID: 08
import duckdb
import time
import logging
from typing import List

from core.utils_execution import log_perf

logger = logging.getLogger(__name__)

class FeatureStoreProcessor:
    """
    [GLOBAL-ARC-12] Dynamic Feature Processing engine for Spatial Feature Store.
    [REG-H3-SCH-02] & [GLOBAL-ARC-45] Strict Flat Relational Schema.
    Eradicates massive arrays (VARCHAR[]) to prevent Vector Capacity Skew and OOMs.
    Horizontalization is replaced by a Vertical Flat Table (h3_index, entity_id, theme, type).
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn

    def process_feature_store(self, source_tables: List[str], output_table_name: str, resolution: int) -> None:
        context_id = "feature_store_build_flat"
        t0 = time.time()

        if not source_tables:
            logger.warning("[GLOBAL-ARC-14] No source tables provided. Triggering empty state logic.")
            self.conn.execute(f"""
                CREATE TABLE {output_table_name} AS 
                SELECT 
                    NULL::BIGINT AS h3_index, 
                    NULL::VARCHAR AS entity_id,
                    NULL::VARCHAR AS theme,
                    NULL::VARCHAR AS type
                WHERE 1=0
            """)
            return

        h3_col = f"h3_res{resolution}"
        
        # 1. Unify and Unnest all sources dynamically, unpacking siblings_ids [REG-FLT-DEDUP-01]
        union_queries = []
        for tbl in source_tables:
            try:
                desc = self.conn.execute(f"DESCRIBE SELECT * FROM {tbl}").fetchall()
                cols = [r[0] for r in desc]
                has_siblings = "siblings_ids" in cols
            except duckdb.BinderException:
                has_siblings = False

            if has_siblings:
                id_expr = "unnest(list_concat([id], COALESCE(siblings_ids, []::VARCHAR[])))"
            else:
                id_expr = "id"

            # [GLOBAL-ARC-45] Restores the subquery to explicitly unnest IDs first, THEN unnest H3.
            # This guarantees the required Cartesian product for siblings without positional skipping.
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
        self.conn.execute(aggregation_sql)
        log_perf("1. Flat EQUI-JOIN Aggregation (Vertical Node Schema Built)", t0, context_id, conn=self.conn)