# core/logic_32_assemble_metrics.py
# VERSION ID: 01
import duckdb
import time
import logging
from pathlib import Path

from core.utils_execution import log_perf

logger = logging.getLogger(__name__)

class MetricsAssembleProcessor:
    """
    [GLOBAL-ARC-42] Reduce Phase: Final Metrics Assembly (The Clean Slate).
    Executes a terminal GROUP BY on the streamed Map chunks to sum the partial intersections 
    across macro-cells. Operates entirely on flat scalar integers [GLOBAL-ARC-45].
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn

    def process_reduce(self, chunks_dir: Path, output_table_name: str) -> None:
        context_id = f"metrics_reduce_{output_table_name}"
        t0 = time.time()

        if not chunks_dir.exists() or not list(chunks_dir.glob("*.parquet")):
            logger.warning(f"[GLOBAL-ARC-14] No chunks found in {chunks_dir.name}. Generating empty state.")
            self.conn.execute(f"""
                CREATE TABLE {output_table_name} AS 
                SELECT 
                    NULL::BIGINT AS origin_h3_res10,
                    NULL::VARCHAR AS costing,
                    NULL::INTEGER AS contour,
                    0::INTEGER AS accessible_places_count,
                    0::INTEGER AS accessible_transit_stops_count,
                    0::INTEGER AS accessible_buildings_count
                WHERE 1=0
            """)
            return

        # 1. Zero-RAM Streaming View over all Map chunks
        self.conn.execute(f"""
            CREATE OR REPLACE TEMP VIEW tmp_chunks_view AS 
            SELECT * FROM read_parquet('{chunks_dir.as_posix()}/*.parquet')
        """)
        
        # 2. Final Reduce (SUM of partial counts per origin)
        sql = f"""
        CREATE TABLE {output_table_name} AS 
        SELECT 
            origin_h3_res10,
            FIRST(costing) AS costing,
            FIRST(contour) AS contour,
            SUM(accessible_places_count)::INTEGER AS accessible_places_count,
            SUM(accessible_transit_stops_count)::INTEGER AS accessible_transit_stops_count,
            SUM(accessible_buildings_count)::INTEGER AS accessible_buildings_count
        FROM tmp_chunks_view
        GROUP BY origin_h3_res10
        ORDER BY origin_h3_res10
        """
        self.conn.execute(sql)
        self.conn.execute("DROP VIEW tmp_chunks_view")
        
        log_perf("1. Reduce Phase: Final Scalar Consolidation", t0, context_id, conn=self.conn)