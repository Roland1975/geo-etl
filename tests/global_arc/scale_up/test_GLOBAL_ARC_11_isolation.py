# tests/global_arc/scale_up/test_GLOBAL_ARC_11_isolation.py

import concurrent.futures
from typing import Any
import pytest

from core.engine import get_duckdb_connection
from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.logic_build_pyramid_poles_nms import BuildPyramidPolesNmsProcessor
from core.logic_enrich_gtfs_layer_res12 import EnrichGtfsLayerRes12Processor
from tests.base_test import BaseGeoETLTest
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


def _worker_gtfs_layer(config: Any, task_id: str) -> int:
    conn = get_duckdb_connection(config, f"ctx_1_{task_id}")
    try:
        proc = EnrichGtfsLayerRes12Processor(conn, config=config)
        proc.process_enrich_gtfs_layer(None, None, None, f"out_1f_{task_id}", f"out_1n_{task_id}")
        res = conn.execute(f"SELECT COUNT(*) FROM out_1n_{task_id}").fetchone()
        return int(res[0]) if res else 0
    finally:
        conn.close()


def _worker_pyramid_poles(config: Any, task_id: str) -> int:
    conn = get_duckdb_connection(config, f"ctx_2_{task_id}")
    try:
        proc = BuildPyramidPolesNmsProcessor(conn, config=config)
        proc.process_pyramid_poles_nms(None, None, None, f"out_2s_{task_id}", f"out_2p_{task_id}")
        res = conn.execute(f"SELECT COUNT(*) FROM out_2p_{task_id}").fetchone()
        return int(res[0]) if res else 0
    finally:
        conn.close()


def _worker_daas_index_res12(config: Any, task_id: str) -> int:
    conn = get_duckdb_connection(config, f"ctx_3_{task_id}")
    try:
        proc = BuildDaasIndexRes12Processor(conn, config=config)
        proc.process_daas_index_res12(None, None, None, None, None, None, None, {}, f"out_idx_{task_id}")
        res = conn.execute(f"SELECT COUNT(*) FROM out_idx_{task_id}").fetchone()
        return int(res[0]) if res else 0
    finally:
        conn.close()


class TestGlobalArc11Isolation(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-11] Validates that concurrent connections do not leak or overlap."""

    @pytest.mark.parametrize(
        ("worker_func", "expected_count"),
        [(_worker_gtfs_layer, 0), (_worker_pyramid_poles, 0), (_worker_daas_index_res12, 0)],
    )
    def test_GLOBAL_ARC_11_multithread_isolation(self, worker_func: Any, expected_count: int) -> None:
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
            futures = [executor.submit(worker_func, self.config, t) for t in ("a", "b", "c")]
            for future in concurrent.futures.as_completed(futures):
                assert future.result() == expected_count
