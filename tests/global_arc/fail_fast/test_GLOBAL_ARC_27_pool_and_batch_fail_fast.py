# tests/global_arc/fail_fast/test_GLOBAL_ARC_27_pool_and_batch_fail_fast.py
# VERSION ID: 02

import time
from typing import Any, Callable, List, Tuple
import pytest

from core.base_processor import BaseMapReduceProcessor
from core.utils.utils_execution import execute_concurrent_batch
from tests.base_test import BaseGeoETLTest


class TestGlobalArc27PoolAndBatchFailFast(BaseGeoETLTest):
    """[GLOBAL-ARC-27] Validates Fail-Fast cancellation and exception bubbling in thread pools and batch executors."""

    def test_GLOBAL_ARC_27_pool_and_batch_fail_fast(self) -> None:
        processor = BaseMapReduceProcessor(self.db, config=self.config, load_spatial=False)

        def _failing_worker(batch: List[int], chunk_id: int) -> None:
            if chunk_id == 0:
                raise RuntimeError("[GLOBAL-ARC-27] Simulated thread worker crash")
            time.sleep(0.05)

        with pytest.raises(RuntimeError, match="Simulated thread worker crash"):
            processor.run_thread_pool(_failing_worker, [[1], [2], [3], [4]], max_workers=2)

        def _ok_task(val: int) -> int:
            time.sleep(0.05)
            return val

        def _bad_task() -> int:
            raise ValueError("[GLOBAL-ARC-27] Simulated concurrent batch failure")

        tasks: List[Tuple[Callable[..., Any], Tuple[Any, ...], str]] = [
            (_bad_task, (), "task_fail"),
            (_ok_task, (1,), "task_1"),
            (_ok_task, (2,), "task_2"),
        ]
        with pytest.raises(ValueError, match="Simulated concurrent batch failure"):
            execute_concurrent_batch(tasks, max_workers=2)