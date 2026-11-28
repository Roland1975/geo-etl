# tests/global_arc/scale_up/test_GLOBAL_ARC_11_isolation.py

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
        contract_ingest = ParquetContractValidator._get_contract(
            "exec_ingest_overture_transit", theme="base", feature_type="water"
        )
        rows = [{
            "id": "'id1'",
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((4.3 50.8, 4.3 50.801, 4.301 50.801, 4.301 50.8, 4.3 50.8))'))",
            "theme": "'base'", "type": "'water'", "version": "1",
            "misc": "{'subtype': 'lake', 'class': 'pond'}"
        }]
        ContractMockBuilder.create_table(conn, table, contract_ingest, rows)
        proc = SpatialIndexingProcessor(conn, [4.3, 50.8, 4.31, 50.81], [10], 5.0, config=config)
        out_tbl = f"out_1_{task_id}"
        proc.process_feature(table, out_tbl, "base", "water")
        schema = {r[0]: r[1] for r in conn.execute(f"DESCRIBE {out_tbl}").fetchall()}
        assert schema["geometry"] == "GEOMETRY('EPSG:3035')"
        res = conn.execute(f"SELECT COUNT(*), MIN(len(h3_res10)) FROM {out_tbl}").fetchone()
        assert res is not None and int(res[1] or 0) >= 1
        return int(res[0])
    finally:
        conn.close()


def _worker_filter_entity_store(config: Any, task_id: str) -> int:
    conn = get_duckdb_connection(config, f"ctx_2_{task_id}")
    try:
        table = f"in_2_{task_id}"
        contract = ParquetContractValidator.get_master_schema_contract([10], include_siblings=False)
        rows = [{
            "id": "'id1'",
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924000 3093000, 3924000 3093010, 3924010 3093010, 3924010 3093000, 3924000 3093000))'))",
            "theme": "'base'", "type": "'water'",
            "misc": "{'class': 'test', 'confidence': 0.9}",
            "h3_res10": "[622053445222498303]::BIGINT[]",
        }]
        ContractMockBuilder.create_table(conn, table, contract, rows)
        proc = SemanticFilteringProcessor(conn, config=config)
        out_tbl = f"out_2_{task_id}"
        proc.process_feature(table, out_tbl, "base", "water", ["test"], 0.8)
        res = conn.execute(f"SELECT COUNT(*), MIN(len(h3_res10)) FROM {out_tbl}").fetchone()
        assert res is not None and int(res[1] or 0) >= 1
        return int(res[0])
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

    @pytest.mark.parametrize(
        ("worker_func", "expected_count"),
        [(_worker_entity_store, 1), (_worker_filter_entity_store, 1), (_worker_daas_index_res12, 0)],
    )
    def test_GLOBAL_ARC_11_multithread_isolation(self, worker_func: Any, expected_count: int) -> None:
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
            futures = [executor.submit(worker_func, self.config, t) for t in ("a", "b", "c")]
            for future in concurrent.futures.as_completed(futures):
                assert future.result() == expected_count
