# core/logic_27_build_spatial_lookups.py
# VERSION ID: 01
import duckdb
import time
import logging

from core.utils_execution import log_perf

logger = logging.getLogger(__name__)

class SpatialLookupsProcessor:
    """
    [GLOBAL-ARC-12] Dynamic Feature Processing engine for Spatial Lookups.
    Generates ultra-compressed vertical tables (entity_id -> h3_res10) for entities
    with massive cardinality (e.g., buildings, addresses) that were purged from the Node Schema.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn

    def process_lookups(self, source_table: str, output_table_name: str, resolution: int = 10) -> None:
        context_id = f"spatial_lookup_{output_table_name}"
        t0 = time.time()

        res_empty = self.conn.execute(f"SELECT COUNT(*) FROM {source_table}").fetchone()
        if res_empty and res_empty[0] == 0:
            logger.warning(f"[GLOBAL-ARC-14] Empty state detected for {output_table_name}.")
            self.conn.execute(f"""
                CREATE TABLE {output_table_name} AS 
                SELECT NULL::VARCHAR AS entity_id, NULL::BIGINT AS h3_res10 WHERE 1=0
            """)
            return

        h3_col = f"h3_res{resolution}"
        
        try:
            desc = self.conn.execute(f"DESCRIBE SELECT * FROM {source_table}").fetchall()
            cols = [r[0] for r in desc]
            has_siblings = "siblings_ids" in cols
        except duckdb.BinderException:
            has_siblings = False

        id_expr = "unnest(list_concat([id], COALESCE(siblings_ids, []::VARCHAR[])))" if has_siblings else "id"

        sql = f"""
            CREATE TABLE {output_table_name} AS 
            SELECT {id_expr} AS entity_id, unnest({h3_col}) AS h3_res10
            FROM {source_table}
            WHERE {h3_col} IS NOT NULL
        """
        
        self.conn.execute(sql)
        log_perf("1. Vertical Lookup Generation & Sibling Unpacking", t0, context_id, conn=self.conn)