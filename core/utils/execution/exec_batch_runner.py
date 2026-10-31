# core/utils/execution/exec_batch_runner.py
# VERSION ID: 01

from concurrent.futures import ThreadPoolExecutor, as_completed
import logging
from typing import Any, Callable, List, Tuple

logger = logging.getLogger(__name__)


def execute_concurrent_batch(
    tasks: List[Tuple[Callable, Tuple, str]], max_workers: int
) -> int:
    total_saved = 0
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures_map = {
            executor.submit(func, *args): task_name for func, args, task_name in tasks
        }
        for future in as_completed(futures_map):
            task_name = futures_map[future]
            try:
                total_saved += future.result()
            except Exception as e:
                logger.error(f"Critical failure while processing task '{task_name}': {str(e)}")
                logger.warning(
                    "🚨 [GLOBAL-ARC-27] Cancelling pending threads to prevent cascading OOM..."
                )
                for f in futures_map.keys():
                    f.cancel()
                executor.shutdown(wait=False, cancel_futures=True)
                if isinstance(e, ValueError):
                    raise ValueError(f"[GLOBAL-ARC-27] {e}") from e
                raise RuntimeError(
                    f"[GLOBAL-ARC-27] Critical failure while processing task '{task_name}': {e}"
                ) from e
    return total_saved