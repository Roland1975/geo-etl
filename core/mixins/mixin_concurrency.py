# core/mixins/mixin_concurrency.py
# VERSION ID: 02

import concurrent.futures
import logging
import math
import multiprocessing
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class ConcurrencyPoolMixin:
    """
    [GLOBAL-ARC-27], [GLOBAL-ARC-31], [GLOBAL-ARC-41], [GLOBAL-ARC-42] & [GLOBAL-ARC-48]
    Disjoint spatial/Z-Order batching and Fail-Fast Spawn ProcessPool / ThreadPool mixin.
    """
    config: Dict[str, Any]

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
                limit_key = (
                    "global.spatial_batch_size_io"
                    if is_io_bound else "global.spatial_batch_size_cpu"
                )
                max_batch_limit = int(self.config[limit_key])
                per_worker = math.ceil(len(items) / max_workers)
                dynamic_batch_size = max(1, min(per_worker, max_batch_limit))
            else:
                dynamic_batch_size = max(1, math.ceil(len(items) / max_workers))
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing explicit hardware constraint: {e}")
            raise e

        batches = [
            items[i:i + dynamic_batch_size]
            for i in range(0, len(items), dynamic_batch_size)
        ]
        return batches, max_workers

    def run_spawn_process_pool(
        self,
        worker_fn: Callable[..., Any],
        batches: List[List[Any]],
        *static_args: Any,
        max_workers: Optional[int] = None,
        on_chunk_done: Optional[Callable[[Any], None]] = None
    ) -> None:
        workers = (
            max_workers
            if max_workers is not None else int(self.config["global.cpu_max_workers"])
        )
        mp_ctx = multiprocessing.get_context("spawn")
        with concurrent.futures.ProcessPoolExecutor(
            max_workers=workers, mp_context=mp_ctx
        ) as executor:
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
                    logger.warning(
                        "🚨 [GLOBAL-ARC-27] Terminating pending processes to prevent cascade..."
                    )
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
        workers = (
            max_workers
            if max_workers is not None else int(self.config["global.io_max_workers"])
        )
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            futures_map = {
                executor.submit(worker_fn, batch, chunk_id, *static_args): chunk_id
                for chunk_id, batch in enumerate(batches)
            }
            for future in concurrent.futures.as_completed(futures_map):
                try:
                    future.result()
                except Exception as e:
                    logger.warning(
                        "🚨 [GLOBAL-ARC-27] Cancelling pending threads to prevent cascading OOM..."
                    )
                    for f in futures_map.keys():
                        f.cancel()
                    executor.shutdown(wait=False, cancel_futures=True)
                    raise e

    def process_resolutions_concurrently(
        self,
        resolutions: List[int],
        worker_fn: Callable[[List[int], int], None]
    ) -> None:
        cpu_workers = (
            int(self.config["global.cpu_max_workers"])
            if "global.cpu_max_workers" in self.config
            else int(self.config["global.max_threads"])
        )
        batches = [[int(r)] for r in resolutions]
        self.run_thread_pool(
            worker_fn, batches, max_workers=max(1, min(len(batches), cpu_workers))
        )