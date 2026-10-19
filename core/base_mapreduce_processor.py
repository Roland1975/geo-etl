# core/base_mapreduce_processor.py
# VERSION ID: 01

import math
import logging
import multiprocessing
import concurrent.futures
from typing import Dict, Any, List, Optional, Tuple, Callable
import duckdb
import pyarrow as pa

from core.base_processor import BaseProcessor
from core.udfs_spatial import register_core_spatial_udfs

logger = logging.getLogger(__name__)


class BaseMapReduceProcessor(BaseProcessor):
    """
    [GLOBAL-ARC-41], [GLOBAL-ARC-42] & [GLOBAL-ARC-48] Base OOP Map-Reduce Processor.
    Centralizes disjoint spatial/Z-Order batching, spawn ProcessPoolExecutor and ThreadPoolExecutor
    orchestration with Fail-Fast cancellation [GLOBAL-ARC-27], and worker C++ thread confinement.
    """
    def compute_batches(
        self,
        items: List[Any],
        is_io_bound: bool = False,
        use_batch_limit: bool = True
    ) -> Tuple[List[List[Any]], int]:
        try:
            workers_key = "global.io_max_workers" if is_io_bound else "global.cpu_max_workers"
            max_workers = int(self.config[workers_key])
            if use_batch_limit:
                limit_key = "global.spatial_batch_size_io" if is_io_bound else "global.spatial_batch_size_cpu"
                max_batch_limit = int(self.config[limit_key])
                dynamic_batch_size = max(1, min(math.ceil(len(items) / max_workers), max_batch_limit))
            else:
                dynamic_batch_size = max(1, math.ceil(len(items) / max_workers))
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing explicit hardware constraint for execution: {e}")
            raise e

        batches = [items[i:i + dynamic_batch_size] for i in range(0, len(items), dynamic_batch_size)]
        return batches, max_workers

    def run_spawn_process_pool(
        self,
        worker_fn: Callable[..., Any],
        batches: List[List[Any]],
        *static_args: Any,
        max_workers: Optional[int] = None,
        on_chunk_done: Optional[Callable[[Any], None]] = None
    ) -> None:
        workers = max_workers if max_workers is not None else int(self.config["global.cpu_max_workers"])
        mp_ctx = multiprocessing.get_context("spawn")
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers, mp_context=mp_ctx) as executor:
            futures_map = {
                executor.submit(worker_fn, batch, chunk_id, *static_args): chunk_id
                for chunk_id, batch in enumerate(batches)
            }
            for future in concurrent.futures.as_completed(futures_map):
                try:
                    res = future.result()
                    if on_chunk_done is not None:
                        on_chunk_done(res)
                except Exception as e:
                    logger.error(f"[GLOBAL-ARC-27] Critical Error in Spawn Process Worker: {e}")
                    logger.warning("🚨 [GLOBAL-ARC-27] Terminating pending processes to prevent cascading failure...")
                    for f in futures_map.keys():
                        f.cancel()
                    executor.shutdown(wait=False, cancel_futures=True)
                    raise e

    def run_thread_pool(
        self,
        worker_fn: Callable[..., Any],
        batches: List[List[Any]],
        *static_args: Any,
        max_workers: Optional[int] = None
    ) -> None:
        workers = max_workers if max_workers is not None else int(self.config["global.io_max_workers"])
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            futures_map = {
                executor.submit(worker_fn, batch, chunk_id, *static_args): chunk_id
                for chunk_id, batch in enumerate(batches)
            }
            for future in concurrent.futures.as_completed(futures_map):
                try:
                    future.result()
                except Exception as e:
                    logger.warning("🚨 [GLOBAL-ARC-27] Cancelling all pending threads to prevent cascading Out-Of-Memory...")
                    for f in futures_map.keys():
                        f.cancel()
                    executor.shutdown(wait=False, cancel_futures=True)
                    raise e

    def process_resolutions_concurrently(
        self,
        resolutions: List[int],
        worker_fn: Callable[[List[int], int], None]
    ) -> None:
        """
        [GLOBAL-ARC-31] & [GLOBAL-ARC-42] Executes multi-resolution builds concurrently across isolated DuckDB workers.
        """
        if "global.cpu_max_workers" in self.config:
            cpu_workers = int(self.config["global.cpu_max_workers"])
        else:
            cpu_workers = int(self.config["global.max_threads"])

        batches = [[int(r)] for r in resolutions]
        max_workers = max(1, min(len(batches), cpu_workers))
        self.run_thread_pool(worker_fn, batches, max_workers=max_workers)

    @staticmethod
    def init_worker_connection(
        config: Dict[str, Any],
        context_id: str,
        throttle_pyarrow: bool = True,
        load_spatial: bool = True,
        register_udfs: bool = True
    ) -> Tuple[duckdb.DuckDBPyConnection, int]:
        if throttle_pyarrow:
            try:
                pa.set_cpu_count(1)
                pa.set_io_thread_count(1)
            except Exception:
                pass

        from core.engine import get_duckdb_connection
        conn_thread = get_duckdb_connection(config, context_id=context_id)
        try:
            if load_spatial:
                conn_thread.execute("LOAD spatial;")
            conn_thread.execute("PRAGMA disable_progress_bar;")
            if register_udfs:
                register_core_spatial_udfs(conn_thread)
            try:
                row_group_size = int(config["global.parquet_row_group_size"])
            except KeyError as e:
                raise KeyError(f"[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config: {e}")
            return conn_thread, row_group_size
        except Exception:
            conn_thread.close()
            raise