# core/logic_30_compute_metrics.py
# VERSION ID: 40

import duckdb
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional

from core.base_processor import BaseMapReduceProcessor
from steps.utils_execution import format_dual_docker_telemetry

logger = logging.getLogger(__name__)


class MetricsComputeProcessor(BaseMapReduceProcessor):
    """
    [GLOBAL-ARC-42], [GLOBAL-ARC-45] & [GLOBAL-ARC-31] Map Phase: Distributed Metrics Computation
    inheriting BaseMapReduceProcessor.
    Strictly exploits the Z-Ordered Flat Relational Schemas (valhalla_flat_h3 & Feature Store).
    [GLOBAL-ARC-50] Partitions work across contiguous Z-Order ranges of origin_h3_cell
    to guarantee 100% Parquet Zone Map data skipping and zero cross-worker duplication.
    [GLOBAL-ARC-46] Real-Time Docker Socket Telemetry.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config if config is not None else {}, load_spatial=True)

    def _process_chunk(
        self,
        batch_origins: List[int],
        chunk_id: int,
        matrix_expr: str,
        fs_expr: str,
        chunks_dir: Path,
        cell_col: str
    ) -> None:
        conn_thread, row_group_size = self.init_worker_connection(
            self.config,
            context_id=f"metrics_worker_{chunk_id}",
            throttle_pyarrow=False,
            load_spatial=True,
            register_udfs=True
        )
        try:
            min_orig = int(batch_origins[0])
            max_orig = int(batch_origins[-1])
            chunk_path = chunks_dir / f"chunk_{chunk_id}.parquet"

            sql = f"""
            COPY (
                WITH chunk_matrix AS (
                    SELECT
                        origin_h3_cell,
                        costing,
                        contour,
                        {cell_col} AS h3_cell
                    FROM {matrix_expr}
                    WHERE origin_h3_cell >= {min_orig} AND origin_h3_cell <= {max_orig}
                ),
                chunk_origins AS (
                    SELECT DISTINCT origin_h3_cell, costing, contour
                    FROM chunk_matrix
                ),
                joined_data AS (
                    SELECT
                        m.origin_h3_cell,
                        fs.theme,
                        fs.type,
                        fs.entity_id
                    FROM chunk_matrix m
                    JOIN {fs_expr} fs ON m.h3_cell = fs.h3_index
                )
                SELECT
                    o.origin_h3_cell,
                    o.costing,
                    o.contour,
                    COUNT(DISTINCT CASE WHEN j.theme = 'places' THEN j.entity_id END)::INTEGER AS accessible_places_count,
                    COUNT(DISTINCT CASE WHEN j.theme = 'transit' AND j.type = 'stop' THEN j.entity_id END)::INTEGER AS accessible_transit_stops_count,
                    COUNT(DISTINCT CASE WHEN j.theme = 'transit' AND j.type = 'route' THEN j.entity_id END)::INTEGER AS accessible_transit_routes_count,
                    COUNT(DISTINCT CASE WHEN j.theme = 'buildings' THEN j.entity_id END)::INTEGER AS accessible_buildings_count
                FROM chunk_origins o
                LEFT JOIN joined_data j ON o.origin_h3_cell = j.origin_h3_cell
                GROUP BY o.origin_h3_cell, o.costing, o.contour
                ORDER BY o.origin_h3_cell
            ) TO '{chunk_path.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})
            """
            conn_thread.execute(sql)

            logger.info(
                f"       -> [Worker {chunk_id}] Flushed {len(batch_origins)} Z-Ordered origins to disk... | {format_dual_docker_telemetry()}"
            )
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Critical Error in Metrics Worker {chunk_id}: {e}")
            raise e
        finally:
            conn_thread.close()

    def process_metrics(self, matrix_expr: str, fs_expr: str, chunks_dir: Path) -> None:
        origins_query = (
            f"SELECT DISTINCT origin_h3_cell FROM {matrix_expr} "
            f"WHERE origin_h3_cell IS NOT NULL ORDER BY origin_h3_cell ASC"
        )
        distinct_origins = [r[0] for r in self.conn.execute(origins_query).fetchall() if r[0] is not None]

        if not distinct_origins:
            logger.warning("[GLOBAL-ARC-14] Empty coverage matrix detected. No chunks to generate.")
            return

        desc = self.conn.execute(f"DESCRIBE SELECT * FROM {matrix_expr}").fetchall()
        cols = [str(r[0]) for r in desc]
        cell_col = "isochrone_h3_cell" if "isochrone_h3_cell" in cols else cols[3]

        chunks_dir.mkdir(parents=True, exist_ok=True)

        batches, max_workers = self.compute_batches(distinct_origins, is_io_bound=False, use_batch_limit=True)
        logger.info(
            f"       -> Spatial Partitioning: Splitting metrics across {len(distinct_origins)} Z-Ordered origins "
            f"into {len(batches)} contiguous batches (Max Threads: {max_workers})... | {format_dual_docker_telemetry()}"
        )

        self.run_thread_pool(
            self._process_chunk,
            batches,
            matrix_expr,
            fs_expr,
            chunks_dir,
            cell_col,
            max_workers=max_workers
        )

        logger.info(f"       -> Map Phase Checkpoint reached. {len(batches)} chunks safely persisted to disk.")