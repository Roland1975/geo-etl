# core/logic_30_compute_metrics.py
# VERSION ID: 37
import duckdb
import logging
import math
from pathlib import Path
import concurrent.futures
from typing import List, Dict, Any, Optional

from core.udfs_spatial import register_core_spatial_udfs
from steps.utils_execution import format_dual_docker_telemetry

logger = logging.getLogger(__name__)


class MetricsComputeProcessor:
    """
    [GLOBAL-ARC-42] & [GLOBAL-ARC-45] Map Phase: Distributed Metrics Computation.
    Strictly exploits the Z-Ordered Flat Relational Schemas (valhalla_flat_h3 & Feature Store).
    [GLOBAL-ARC-50] Partitions work across contiguous Z-Order ranges of origin_h3_res10
    to guarantee 100% Parquet Zone Map data skipping and zero cross-worker duplication.
    [GLOBAL-ARC-46] Real-Time Docker Socket Telemetry.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None):
        self.conn = conn
        self.config = config if config is not None else {}
        self.conn.execute("LOAD spatial;")
        self._register_udfs(self.conn)

    def _register_udfs(self, target_conn: duckdb.DuckDBPyConnection) -> None:
        register_core_spatial_udfs(target_conn)

    def _process_chunk(
        self,
        batch_origins: List[int],
        chunk_id: int,
        matrix_expr: str,
        fs_expr: str,
        chunks_dir: Path,
        cell_col: str
    ) -> None:
        from core.engine import get_duckdb_connection

        conn_thread = get_duckdb_connection(self.config, context_id=f"metrics_worker_{chunk_id}")

        try:
            conn_thread.execute("LOAD spatial;")
            conn_thread.execute("PRAGMA disable_progress_bar;")
            self._register_udfs(conn_thread)

            try:
                row_group_size = int(self.config["global.parquet_row_group_size"])
            except KeyError as e:
                raise KeyError(f"[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config: {e}")

            min_orig = int(batch_origins[0])
            max_orig = int(batch_origins[-1])
            chunk_path = chunks_dir / f"chunk_{chunk_id}.parquet"

            sql = f"""
            COPY (
                WITH chunk_matrix AS (
                    SELECT
                        origin_h3_res10,
                        costing,
                        contour,
                        {cell_col} AS h3_cell
                    FROM {matrix_expr}
                    WHERE origin_h3_res10 >= {min_orig} AND origin_h3_res10 <= {max_orig}
                ),
                chunk_origins AS (
                    SELECT DISTINCT origin_h3_res10, costing, contour
                    FROM chunk_matrix
                ),
                joined_data AS (
                    SELECT
                        m.origin_h3_res10,
                        fs.theme,
                        fs.entity_id
                    FROM chunk_matrix m
                    JOIN {fs_expr} fs ON m.h3_cell = fs.h3_index
                )
                SELECT
                    o.origin_h3_res10,
                    o.costing,
                    o.contour,
                    COUNT(DISTINCT CASE WHEN j.theme = 'places' THEN j.entity_id END)::INTEGER AS accessible_places_count,
                    COUNT(DISTINCT CASE WHEN j.theme = 'transit' THEN j.entity_id END)::INTEGER AS accessible_transit_stops_count,
                    COUNT(DISTINCT CASE WHEN j.theme = 'buildings' THEN j.entity_id END)::INTEGER AS accessible_buildings_count
                FROM chunk_origins o
                LEFT JOIN joined_data j ON o.origin_h3_res10 = j.origin_h3_res10
                GROUP BY o.origin_h3_res10, o.costing, o.contour
                ORDER BY o.origin_h3_res10
            ) TO '{chunk_path.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})
            """
            conn_thread.execute(sql)

            telemetry_str = format_dual_docker_telemetry()
            logger.info(
                f"       -> [Worker {chunk_id}] Flushed {len(batch_origins)} Z-Ordered origins to disk... | {telemetry_str}"
            )

        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Critical Error in Metrics Worker {chunk_id}: {e}")
            raise e
        finally:
            conn_thread.close()

    def process_metrics(self, matrix_expr: str, fs_expr: str, chunks_dir: Path) -> None:
        origins_query = (
            f"SELECT DISTINCT origin_h3_res10 FROM {matrix_expr} "
            f"WHERE origin_h3_res10 IS NOT NULL ORDER BY origin_h3_res10 ASC"
        )
        distinct_origins = [r[0] for r in self.conn.execute(origins_query).fetchall() if r[0] is not None]

        if not distinct_origins:
            logger.warning("[GLOBAL-ARC-14] Empty coverage matrix detected. No chunks to generate.")
            return

        desc = self.conn.execute(f"DESCRIBE SELECT * FROM {matrix_expr}").fetchall()
        cols = [str(r[0]) for r in desc]
        cell_col = "isochrone_h3_cell" if "isochrone_h3_cell" in cols else "h3_cell_res10"

        chunks_dir.mkdir(parents=True, exist_ok=True)

        try:
            max_batch_limit = int(self.config["global.spatial_batch_size_cpu"])
            max_workers = int(self.config["global.cpu_max_workers"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing explicit hardware profile constraint for execution: {e}")
            raise e

        dynamic_batch_size = max(1, min(math.ceil(len(distinct_origins) / max_workers), max_batch_limit))
        batches = [
            distinct_origins[i:i + dynamic_batch_size]
            for i in range(0, len(distinct_origins), dynamic_batch_size)
        ]

        telemetry_str = format_dual_docker_telemetry()
        logger.info(
            f"       -> Spatial Partitioning: Splitting metrics across {len(distinct_origins)} Z-Ordered origins "
            f"into {len(batches)} contiguous batches of {dynamic_batch_size} (Max Threads: {max_workers})... | {telemetry_str}"
        )

        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures_map = {}
            for chunk_id, batch in enumerate(batches):
                future = executor.submit(
                    self._process_chunk,
                    batch,
                    chunk_id,
                    matrix_expr,
                    fs_expr,
                    chunks_dir,
                    cell_col
                )
                futures_map[future] = chunk_id

            for future in concurrent.futures.as_completed(futures_map):
                try:
                    future.result()
                except Exception as e:
                    logger.warning("🚨 [GLOBAL-ARC-27] Cancelling all pending threads to prevent cascading Out-Of-Memory...")
                    for f in futures_map.keys():
                        f.cancel()
                    executor.shutdown(wait=False, cancel_futures=True)
                    raise e

        logger.info(f"       -> Map Phase Checkpoint reached. {len(batches)} chunks safely persisted to disk.")