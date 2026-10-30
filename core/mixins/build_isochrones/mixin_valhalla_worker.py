# core/mixins/build_isochrones/mixin_valhalla_worker.py
# VERSION ID: 02

import logging
from pathlib import Path
import threading
from typing import Any, Callable, Dict, List, Tuple
import duckdb

from core.utils.utils_execution import format_dual_docker_telemetry, get_docker_stats

logger = logging.getLogger(__name__)


class ValhallaWorkerMixin:
    """[GLOBAL-ARC-31] & [GLOBAL-ARC-47] Telemetry progress & I/O chunk worker mixin for Stage 31."""
    config: Dict[str, Any]
    total_calls: int
    processed_calls: int
    peak_memory_mb: float
    lock: threading.Lock
    init_worker_connection: Callable[..., Tuple[duckdb.DuckDBPyConnection, int]]
    _register_udfs: Callable[[duckdb.DuckDBPyConnection], None]

    def _update_progress(self, costing: str, contour: int, batch_size: int = 1) -> None:
        with self.lock:
            prev_calls = self.processed_calls
            self.processed_calls += batch_size
            current_mem = float(get_docker_stats("geo-etl")["ram_mb"])
            if current_mem > self.peak_memory_mb:
                self.peak_memory_mb = current_mem
            if self.total_calls > 0:
                interval = max(1, self.total_calls // 10)
                if (
                    (self.processed_calls // interval) > (prev_calls // interval)
                    or (self.processed_calls >= self.total_calls and prev_calls < self.total_calls)
                ):
                    pct = min((self.processed_calls / self.total_calls) * 100, 100)
                    logger.info(
                        f"   ⏳ [{costing.upper()} - {contour}m] Routing: "
                        f"{self.processed_calls}/{self.total_calls} ({pct:.0f}%) | {format_dual_docker_telemetry()}"
                    )

    def _process_chunk(
        self,
        batch_cells: List[int],
        chunk_id: int,
        origins_expr: str,
        temp_dir: Path,
        costing: str,
        contour: int,
        opts_str: str,
        island_threshold: float,
        sql_template: str,
    ) -> None:
        conn_thread, row_group_size = self.init_worker_connection(
            self.config,
            context_id=f"valhalla_worker_{chunk_id}",
            throttle_pyarrow=False,
            load_spatial=True,
            register_udfs=False,
        )
        try:
            self._register_udfs(conn_thread)
            cells_str = ", ".join(str(c) for c in batch_cells)
            chunk_path = temp_dir / f"chunk_{chunk_id}.parquet"
            conn_thread.execute(
                f"CREATE TEMP TABLE tmp_chunk_origins AS SELECT origin_h3_cell, lon, lat "
                f"FROM {origins_expr} WHERE macro_cell_res8 IN ({cells_str}) ORDER BY origin_h3_cell ASC"
            )
            chunk_sql = sql_template.format(
                costing=costing, contour=contour, opts_str=opts_str, island_threshold=island_threshold
            )
            conn_thread.execute(
                f"COPY ({chunk_sql}) TO '{chunk_path.as_posix()}' "
                f"(FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})"
            )
            logger.info(
                f"       -> [Worker {chunk_id}] Flushed {len(batch_cells)} macro-cells... "
                f"| {format_dual_docker_telemetry()}"
            )
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Critical Error in Valhalla Worker {chunk_id}: {e}")
            raise RuntimeError(
                f"[GLOBAL-ARC-27] Critical Error in Valhalla Worker {chunk_id}: {e}"
            ) from e
        finally:
            conn_thread.close()