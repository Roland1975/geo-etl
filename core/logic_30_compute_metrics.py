# core/logic_30_compute_metrics.py
# VERSION ID: 35
import duckdb
import logging
import psutil
import math
from pathlib import Path
import concurrent.futures
from typing import List, Dict, Any, Optional

from core.udfs_spatial import register_core_spatial_udfs
from steps.utils_execution import get_docker_stats, get_system_cpu

logger = logging.getLogger(__name__)

class MetricsComputeProcessor:
    """
    [GLOBAL-ARC-42] & [GLOBAL-ARC-45] Map Phase: Distributed Metrics Computation.
    Strictly exploits the new Flat Relational Schemas.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None):
        self.conn = conn
        self.config = config if config is not None else {}
        self.conn.execute("LOAD spatial;")
        self._register_udfs(self.conn)

    def _register_udfs(self, target_conn: duckdb.DuckDBPyConnection) -> None:
        register_core_spatial_udfs(target_conn)

    def _process_chunk(self, batch_cells: List[int], chunk_id: int, matrix_expr: str, fs_expr: str, chunks_dir: Path) -> None:
        from core.engine import get_duckdb_connection
        
        conn_thread = get_duckdb_connection(self.config, context_id=f"metrics_worker_{chunk_id}")
        
        try:
            conn_thread.execute("LOAD spatial;")
            self._register_udfs(conn_thread)
            
            try:
                row_group_size = int(self.config["global.parquet_row_group_size"])
            except KeyError as e:
                raise KeyError(f"[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config: {e}")
                
            cells_str = ", ".join(str(c) for c in batch_cells)
            chunk_path = chunks_dir / f"chunk_{chunk_id}.parquet"

            sql = f"""
            COPY (
                WITH chunk_origins AS (
                    SELECT DISTINCT origin_h3_res10, costing, contour 
                    FROM {matrix_expr} 
                    WHERE parent_h3_res9 IN ({cells_str})
                ),
                joined_data AS (
                    SELECT 
                        m.origin_h3_res10,
                        fs.theme,
                        fs.entity_id
                    FROM {matrix_expr} m
                    JOIN {fs_expr} fs ON m.h3_cell_res10 = fs.h3_index
                    WHERE m.parent_h3_res9 IN ({cells_str})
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
            ) TO '{chunk_path.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})
            """
            conn_thread.execute(sql)
            
            current_mem = psutil.Process().memory_info().rss / (1024 * 1024)
            current_cpu = get_system_cpu()
            
            d_stats = get_docker_stats("valhalla")
            val_str = ""
            if d_stats.get("ram_mb") is not None and d_stats.get("cpu_percent") is not None:
                val_str = f" | Valhalla: {d_stats['ram_mb']:.1f} MB / {d_stats['cpu_percent']:.1f}% CPU"
                
            logger.info(f"       -> [Worker {chunk_id}] Flushed {len(batch_cells)} macro-cells to disk... | OS: {current_mem:.1f} MB / {current_cpu:.1f}% CPU{val_str}")
            
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Critical Error in Metrics Worker {chunk_id}: {e}")
            raise e
        finally:
            conn_thread.close()

    def process_metrics(self, matrix_expr: str, fs_expr: str, chunks_dir: Path) -> None:
        res = self.conn.execute(f"SELECT COUNT(DISTINCT origin_h3_res10) FROM {matrix_expr}").fetchone()
        total_origins = res[0] if res else 0
        
        if total_origins == 0:
            logger.warning("[GLOBAL-ARC-14] Empty coverage matrix detected. No chunks to generate.")
            return

        chunks_dir.mkdir(parents=True, exist_ok=True)
        
        macro_cells_query = f"SELECT DISTINCT parent_h3_res9 FROM {matrix_expr} WHERE parent_h3_res9 IS NOT NULL"
        macro_cells = [r[0] for r in self.conn.execute(macro_cells_query).fetchall() if r[0] is not None]
        
        try:
            max_batch_limit = int(self.config["global.spatial_batch_size_cpu"])
            max_workers = int(self.config["global.cpu_max_workers"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing explicit hardware profile constraint for execution: {e}")
            raise e
            
        dynamic_batch_size = max(1, min(math.ceil(len(macro_cells) / max_workers), max_batch_limit))
        batches = [macro_cells[i:i + dynamic_batch_size] for i in range(0, len(macro_cells), dynamic_batch_size)]
        
        # Injection de la télémétrie avant le découpage
        current_mem = psutil.Process().memory_info().rss / (1024 * 1024)
        current_cpu = get_system_cpu()
        
        d_stats = get_docker_stats("valhalla")
        val_str = ""
        if d_stats.get("ram_mb") is not None and d_stats.get("cpu_percent") is not None:
            val_str = f" | Valhalla: {d_stats['ram_mb']:.1f} MB / {d_stats['cpu_percent']:.1f}% CPU"
            
        logger.info(f"       -> Spatial Partitioning: Splitting metrics across {len(macro_cells)} macro-cells into {len(batches)} batches of {dynamic_batch_size} (Max Threads: {max_workers})... | OS: {current_mem:.1f} MB / {current_cpu:.1f}% CPU{val_str}")
        
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures_map = {}
            for chunk_id, batch in enumerate(batches):
                future = executor.submit(self._process_chunk, batch, chunk_id, matrix_expr, fs_expr, chunks_dir)
                futures_map[future] = chunk_id
                
            for future in concurrent.futures.as_completed(futures_map):
                try:
                    future.result()
                except Exception as e:
                    logger.warning(f"🚨 [GLOBAL-ARC-27] Cancelling all pending threads to prevent cascading Out-Of-Memory...")
                    for f in futures_map.keys():
                        f.cancel()
                    executor.shutdown(wait=False, cancel_futures=True)
                    raise e

        logger.info(f"       -> Map Phase Checkpoint reached. {len(batches)} chunks safely persisted to disk.")