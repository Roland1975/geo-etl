# core/mixins/base_mapreduce/mixin_batch_concurrency.py

import concurrent.futures
import logging
import math
import multiprocessing
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class BatchConcurrencyMixin:
    """
    [GLOBAL-ARC-27], [GLOBAL-ARC-31], [GLOBAL-ARC-42] & [GLOBAL-ARC-48]
    Disjoint batching and Spawn ProcessPoolExecutor orchestration mixin.
    """
    config: Dict[str, Any]

    def compute_batches(
        self,
        items: List[Any],
        is_io_bound: bool = False,
        use_batch_limit: bool = True,
        micro_batch_size: Optional[int] = None,
    ) -> Tuple[List[List[Any]], int]:
        try:
            workers_key = (
                "global.io_max_workers" if is_io_bound else "global.cpu_max_workers"
            )
            max_workers = int(self.config[workers_key])
            if not items:
                return [], max_workers
            if micro_batch_size is not None and micro_batch_size > 0:
                num_batches = max(1, min(len(items), max_workers * int(micro_batch_size)))
                return [items[b::num_batches] for b in range(num_batches)], max_workers
            if use_batch_limit:
                limit_key = (
                    "global.spatial_batch_size_io"
                    if is_io_bound
                    else "global.spatial_batch_size_cpu"
                )
                max_batch_limit = int(self.config[limit_key])
                per_worker = math.ceil(len(items) / max_workers)
                dynamic_batch_size = max(1, min(per_worker, max_batch_limit))
            else:
                dynamic_batch_size = max(1, math.ceil(len(items) / max_workers))
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing explicit hardware constraint: {e}")
            raise KeyError(f"[GLOBAL-ARC-25] Missing explicit hardware constraint: {e}") from e

        batches = [
            items[i : i + dynamic_batch_size]
            for i in range(0, len(items), dynamic_batch_size)
        ]
        return batches, max_workers

    def run_spawn_process_pool(
        self,
        worker_fn: Callable[..., Any],
        batches: List[List[Any]],
        *static_args: Any,
        max_workers: Optional[int] = None,
        on_chunk_done: Optional[Callable[[Any], None]] = None,
    ) -> None:
        workers = (
            max_workers
            if max_workers is not None
            else int(self.config["global.cpu_max_workers"])
        )
        mp_ctx = multiprocessing.get_context("spawn")
        executor = concurrent.futures.ProcessPoolExecutor(
            max_workers=workers, mp_context=mp_ctx
        )
        aborted = False
        try:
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
                    aborted = True
                    logger.error(
                        f"[GLOBAL-ARC-27] Critical Error in Spawn Process Worker: {e}"
                    )
                    logger.warning(
                        "🚨 [GLOBAL-ARC-27] Terminating pending processes to prevent cascade..."
                    )
                    for f in futures_map.keys():
                        f.cancel()
                    executor.shutdown(wait=False, cancel_futures=True)
                    raise RuntimeError(
                        f"[GLOBAL-ARC-27] Critical Error in Spawn Process Worker: {e}"
                    ) from e
        finally:
            if not aborted:
                executor.shutdown(wait=True)
