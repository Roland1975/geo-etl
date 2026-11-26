# tests/global_arc/fail_fast/test_GLOBAL_ARC_27_pool_and_batch_fail_fast.py

import concurrent.futures
import time
from typing import Any, Callable, List, Tuple
from unittest.mock import MagicMock, patch
import pytest

from core.base_processor import BaseMapReduceProcessor
from core.utils.execution import exec_batch_runner
from core.utils.utils_execution import execute_concurrent_batch
from tests.base_test import BaseGeoETLTest
from tools.mixins.build_valhalla_isochrones.mixin_iso_fetcher import IsoFetcherMixin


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

        shutdown_calls: List[Tuple[bool, bool]] = []
        orig_tpe_shutdown = concurrent.futures.ThreadPoolExecutor.shutdown
        orig_ppe_shutdown = concurrent.futures.ProcessPoolExecutor.shutdown

        def _spy_tpe_shutdown(self_pool: Any, wait: bool = True, *, cancel_futures: bool = False) -> None:
            shutdown_calls.append((wait, cancel_futures))
            orig_tpe_shutdown(self_pool, wait=wait, cancel_futures=cancel_futures)

        with patch.object(concurrent.futures.ThreadPoolExecutor, "shutdown", _spy_tpe_shutdown):
            with pytest.raises(RuntimeError, match="Simulated thread worker crash"):
                processor.run_thread_pool(_failing_worker, [[1], [2]], max_workers=2)
        assert shutdown_calls == [(False, True)]

        ppe_shutdown_calls: List[Tuple[bool, bool]] = []

        class _FakeProcPool:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                pass

            def submit(self, fn: Any, *args: Any, **kwargs: Any) -> concurrent.futures.Future[Any]:
                fut: concurrent.futures.Future[Any] = concurrent.futures.Future()
                fut.set_exception(RuntimeError("boom_proc"))
                return fut

            def shutdown(self, wait: bool = True, cancel_futures: bool = False) -> None:
                ppe_shutdown_calls.append((wait, cancel_futures))

        assert callable(orig_ppe_shutdown)
        with patch("concurrent.futures.ProcessPoolExecutor", _FakeProcPool):
            with pytest.raises(RuntimeError, match="boom_proc"):
                processor.run_spawn_process_pool(_failing_worker, [[1], [2]], max_workers=2)
        assert ppe_shutdown_calls == [(False, True)]

        r_400 = MagicMock(status_code=400, text="unreachable")
        prof = {
            "mode": "pedestrian", "costing": "pedestrian", "contours": [5],
            "denoise": 0.5, "generalize": 20.0, "costing_options": {}, "date_time_type": 0,
        }
        with patch("requests.Session.post", return_value=r_400):
            rows_iso, ok_iso, sk_iso = IsoFetcherMixin.fetch_isochrone_wkb_chunk(
                ["http://v1:8002"], [(1001, 50.81, 4.35), (1002, 50.82, 4.36)],
                prof, "2026-05-12T08:00", 10, 2, 0,
            )
        assert rows_iso == [] and ok_iso == [] and sk_iso == 2
        assert len(exec_batch_runner._ACTIVE_SESSIONS) == 0