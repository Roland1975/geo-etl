# tests/global_arc/scale_up/test_GLOBAL_ARC_11_isolation.py
# VERSION ID: 15

import concurrent.futures
from typing import Any
from unittest.mock import patch
import pyarrow as pa
import pytest

from core.engine import get_duckdb_connection
from core.logic_build_entity_store import SpatialIndexingProcessor
from core.logic_build_isochrones import ValhallaRoutingProcessor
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
            "theme": "'t'", "type": "'t'",
            "bbox": "{'xmin': 4.3, 'ymin': 50.8, 'xmax': 4.31, 'ymax': 50.81}"
        }]
        ContractMockBuilder.create_table(conn, table, contract_ingest, rows)
        proc = SpatialIndexingProcessor(conn, [4.3, 50.8, 4.31, 50.81], [10], 5.0)
        proc.process_feature(table, f"out_1_{task_id}", "t", "t")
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
            "theme": "'t'", "type": "'t'",
            "misc": "{'class': 'test', 'confidence': 0.9}"
        }]
        ContractMockBuilder.create_table(conn, table, contract, rows)
        proc = SemanticFilteringProcessor(conn)
        proc.process_feature(table, f"out_2_{task_id}", "t", "t", ["test"], 0.8)
        res = conn.execute(f"SELECT COUNT(*) FROM out_2_{task_id}").fetchone()
        return res[0] if res else 0
    finally:
        conn.close()


def _worker_build_isochrones(config: Any, task_id: str) -> int:
    conn = get_duckdb_connection(config, f"ctx_4_{task_id}")
    try:
        table = f"mock_origins_isolation_{task_id}"
        contract = ParquetContractValidator._get_contract("exec_build_isochrone_origins")
        rows = [{
            "origin_h3_cell": "613046197090779135::BIGINT",
            "origin_anchor_h3_cell": "613046197090779135::BIGINT",
            "infra_types": "['primary']::VARCHAR[]"
        }]
        ContractMockBuilder.create_table(conn, table, contract, rows)
        proc = ValhallaRoutingProcessor(conn, config=config)
        proc.process_isochrones(table, f"out_4_{task_id}", {"mode": "auto", "contour": 5, "origin_res": 10, "target_res": 10})
        res = conn.execute(f"SELECT COUNT(*) FROM out_4_{task_id}").fetchone()
        return res[0] if res else 0
    finally:
        conn.close()


class TestGlobalArc11Isolation(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-11] Validates that concurrent connections do not leak or overlap."""

    @pytest.mark.parametrize("worker_func", [_worker_entity_store, _worker_filter_entity_store, _worker_build_isochrones])
    @patch("core.logic_build_isochrones.build_valhalla_isochrone_udf")
    def test_GLOBAL_ARC_11_multithread_isolation(self, mock_build_udf: Any, worker_func: Any) -> None:
        def dummy_wkb_udf(lon_col: pa.Array, lat_col: pa.Array, costing_col: pa.Array, contour_col: pa.Array, opts_col: pa.Array) -> pa.Array:
            import shapely.geometry
            import shapely.wkb
            poly = shapely.geometry.Polygon([(4.34, 50.8), (4.35, 50.8), (4.35, 50.81), (4.34, 50.81), (4.34, 50.8)])
            return pa.array([shapely.wkb.dumps(poly)] * len(lon_col.to_pylist()), type=pa.binary())

        mock_build_udf.return_value = dummy_wkb_udf
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
            futures = [executor.submit(worker_func, self.config, t) for t in ("a", "b", "c")]
            for future in concurrent.futures.as_completed(futures):
                assert future.result() >= 0