# core/logic_assemble_metrics.py
# VERSION ID: 06

import duckdb
import time
import logging
from pathlib import Path
from typing import Optional, Dict, Any

from core.base_processor import BaseProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils_execution import log_perf

logger = logging.getLogger(__name__)


class MetricsAssembleProcessor(BaseProcessor):
    """
    [GLOBAL-ARC-42], [GLOBAL-ARC-44] & [GLOBAL-ARC-31] Reduce Phase: Final Metrics Assembly
    (The Clean Slate) inheriting BaseProcessor.
    Executes a terminal GROUP BY on the streamed Map chunks to sum the partial intersections
    across macro-cells. Operates entirely on flat scalar integers [GLOBAL-ARC-45] [REG-METRICS-01].
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=False)

    def process_reduce(self, chunks_dir: Path, output_table_name: str) -> None:
        context_id = f"metrics_reduce_{output_table_name}"
        t0 = time.time()

        if not chunks_dir.exists() or not list(chunks_dir.glob("*.parquet")):
            logger.warning(f"[GLOBAL-ARC-14] No chunks found in {chunks_dir.name}. Generating empty state.")
            contract = ParquetContractValidator.get_metrics_schema_contract()
            self.create_empty_contract_relation(output_table_name, contract, is_view=False)
            return

        self.conn.execute(f"""
            CREATE OR REPLACE TEMP VIEW tmp_chunks_view AS
            SELECT * FROM read_parquet('{chunks_dir.as_posix()}/*.parquet')
        """)

        sql = f"""
        CREATE TABLE {output_table_name} AS
        SELECT
            origin_h3_cell,
            FIRST(costing) AS costing,
            FIRST(contour) AS contour,
            SUM(accessible_places_count)::INTEGER AS accessible_places_count,
            SUM(accessible_parks_count)::INTEGER AS accessible_parks_count,
            SUM(accessible_stops_tram_count)::INTEGER AS accessible_stops_tram_count,
            SUM(accessible_stops_bus_count)::INTEGER AS accessible_stops_bus_count,
            SUM(accessible_stops_metro_count)::INTEGER AS accessible_stops_metro_count,
            SUM(accessible_stops_rail_count)::INTEGER AS accessible_stops_rail_count,
            SUM(accessible_routes_tram_count)::INTEGER AS accessible_routes_tram_count,
            SUM(accessible_routes_bus_count)::INTEGER AS accessible_routes_bus_count,
            SUM(accessible_routes_metro_count)::INTEGER AS accessible_routes_metro_count,
            SUM(accessible_routes_rail_count)::INTEGER AS accessible_routes_rail_count,
            SUM(accessible_roads_primary_count)::INTEGER AS accessible_roads_primary_count,
            SUM(accessible_roads_secondary_count)::INTEGER AS accessible_roads_secondary_count,
            SUM(accessible_roads_tertiary_count)::INTEGER AS accessible_roads_tertiary_count,
            SUM(accessible_roads_residential_count)::INTEGER AS accessible_roads_residential_count
        FROM tmp_chunks_view
        GROUP BY origin_h3_cell
        ORDER BY origin_h3_cell
        """
        self.conn.execute(sql)
        self.conn.execute("DROP VIEW tmp_chunks_view")

        log_perf("1. Reduce Phase: Final Scalar Consolidation", t0, context_id, conn=self.conn)