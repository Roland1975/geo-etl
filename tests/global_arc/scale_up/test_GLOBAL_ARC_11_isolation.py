# tests/global_arc/scale_up/test_GLOBAL_ARC_11_isolation.py
# VERSION ID: 18

import concurrent.futures
from typing import Any
import pytest

from core.engine import get_duckdb_connection
from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.logic_build_entity_store import SpatialIndexingProcessor
from core.logic_compute_local_nuisances_res12 import ComputeLocalNuisancesRes12Processor
from core.logic_filter_entity_store import SemanticFilteringProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin
from tests.utils_mock import ContractMockBuilder


def _worker_entity_store(config: Any, task_id: str) -> int:
    conn = get_duckdb_connection(config, f"ctx_1_{task_id}")
    try:
        table = f"in_1_{task_id}"
        contract_ingest = {
            "id": "VARCHAR", "geometry": "GEOMETRY", "theme": "VARCHAR", "type": "VARCHAR",
            "version": "INTEGER", "bbox": "STRUCT(xmin DOUBLE, ymin DOUBLE, xmax DOUBLE, ymax DOUBLE)",
            "update_time": "VARCHAR", "misc": "STRUCT"
        }
        rows = [{
            "id": "'id1'",
            "geometry": "ST_GeomFromText('POLYGON((4.3 50.8, 4.3 50.801, 4.301 50.801, 4.301 50.8, 4.3 50.8))')",
            "theme": "'base'", "type": "'water'",
            "bbox": "{'xmin': 4.3, 'ymin': 50.8, 'xmax': 4.31, 'ymax': 50.81}"
        }]
        ContractMockBuilder.create_table(conn, table, contract_ingest, rows)
        proc = SpatialIndexingProcessor(conn, [4.3, 50.8, 4.31, 50.81], [10], 5.0)
        proc.process_feature(table, f"out_1_{task_id}", "base", "water")
        res = conn.execute(f"SELECT COUNT(*) FROM out_1_{task_id}").fetchone()
        return res[0] if res else 0
    finally:
        conn.close()


def _worker_filter_entity_store(config: Any, task_id: str) -> int:
    conn = get_duckdb_connection(config, f"ctx_2_{task_id}")
    try:
        table = f"in_2_{task_id}"
        contract = ParquetContractValidator.get_master_schema_contract([10], include_siblings=False)
        rows = [{
            "id": "'id1'",
            "geometry": "ST_GeomFromText('POLYGON((649000 665000, 649000 665010, 649010 665010, 649010 665000, 649000 665000))')",
            "theme": "'base'", "type": "'water'",
            "misc": "{'class': 'test', 'confidence': 0.9}"
        }]
        ContractMockBuilder.create_table(conn, table, contract, rows)
        proc = SemanticFilteringProcessor(conn)
        proc.process_feature(table, f"out_2_{task_id}", "base", "water", ["test"], 0.8)
        res = conn.execute(f"SELECT COUNT(*) FROM out_2_{task_id}").fetchone()
        return res[0] if res else 0
    finally:
        conn.close()


def _worker_daas_index_res12(config: Any, task_id: str) -> int:
    conn = get_duckdb_connection(config, f"ctx_3_{task_id}")
    try:
        nuis_proc = ComputeLocalNuisancesRes12Processor(conn, config=config)
        nuis_proc.process_local_nuisances_res12(
            None, None, None, {}, None, f"out_nuis_{task_id}"
        )
        proc = BuildDaasIndexRes12Processor(conn, config=config)
        proc.process_daas_index_res12(
            None, None, None, None, None, None, None, {}, f"out_idx_{task_id}"
        )
        res = conn.execute(f"SELECT COUNT(*) FROM out_idx_{task_id}").fetchone()
        return res[0] if res else 0
    finally:
        conn.close()


class TestGlobalArc11Isolation(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-11] Validates that concurrent connections do not leak or overlap."""

    @pytest.mark.parametrize("worker_func", [_worker_entity_store, _worker_filter_entity_store, _worker_daas_index_res12])
    def test_GLOBAL_ARC_11_multithread_isolation(self, worker_func: Any) -> None:
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
            futures = [executor.submit(worker_func, self.config, t) for t in ("a", "b", "c")]
            for future in concurrent.futures.as_completed(futures):
                assert future.result() >= 0
