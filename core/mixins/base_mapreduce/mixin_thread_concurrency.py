# core/mixins/base_mapreduce/mixin_thread_concurrency.py
# VERSION ID: 02

import concurrent.futures
import logging
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)


class ThreadPoolConcurrencyMixin:
    """
    [GLOBAL-ARC-27], [GLOBAL-ARC-31] & [GLOBAL-ARC-42]
    Fail-Fast ThreadPoolExecutor and multi-resolution concurrency mixin.
    """
    config: Dict[str, Any]

    def run_thread_pool(
        self,
        worker_fn: Callable[..., Any],
        batches: List[List[Any]],
        *static_args: Any,
        max_workers: Optional[int] = None,
    ) -> None:
        workers = (
            max_workers
            if max_workers is not None
            else int(self.config["global.io_max_workers"])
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
                    raise RuntimeError(
                        f"[GLOBAL-ARC-27] Critical Error in Thread Worker: {e}"
                    ) from e

    def process_resolutions_concurrently(
        self,
        resolutions: List[int],
        worker_fn: Callable[[List[int], int], None],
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