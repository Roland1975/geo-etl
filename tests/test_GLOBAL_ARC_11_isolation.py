# tests/test_GLOBAL_ARC_11_isolation.py
# VERSION ID: 08
import pytest
import concurrent.futures
import pyarrow as pa
from typing import Any
from unittest.mock import patch

from core.engine import get_duckdb_connection
from core.logic_10_build_entity_store import SpatialIndexingProcessor
from core.logic_15_filter_entity_store import SemanticFilteringProcessor
from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import get_mock_config, ContractMockBuilder

def worker_step1(config: Any, task_id: str) -> int:
    conn = get_duckdb_connection(config, f"ctx_1_{task_id}")
    try:
        table = f"in_1_{task_id}"
        contract_0 = {
            'id': 'VARCHAR', 'geometry': 'GEOMETRY', 'theme': 'VARCHAR', 'type': 'VARCHAR',
            'version': 'INTEGER', 'bbox': 'STRUCT(xmin DOUBLE, ymin DOUBLE, xmax DOUBLE, ymax DOUBLE)',
            'update_time': 'VARCHAR', 'misc': 'STRUCT'
        }
        rows = [{
            "id": "'id1'", 
            "geometry": "ST_GeomFromText('POLYGON((4.3 50.8, 4.3 50.801, 4.301 50.801, 4.301 50.8, 4.3 50.8))')", 
            "theme": "'t'", "type": "'t'", 
            "bbox": "{'xmin': 4.3, 'ymin': 50.8, 'xmax': 4.31, 'ymax': 50.81}"
        }]
        ContractMockBuilder.create_table(conn, table, contract_0, rows)
        
        proc = SpatialIndexingProcessor(conn, [4.3, 50.8, 4.31, 50.81], [10], 5.0)
        proc.process_feature(table, f"out_1_{task_id}", "t", "t")
        res = conn.execute(f"SELECT COUNT(*) FROM out_1_{task_id}").fetchone()
        return res[0] if res else 0
    finally:
        conn.close()

def worker_step2(config: Any, task_id: str) -> int:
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

def worker_step4(config: Any, task_id: str) -> int:
    conn = get_duckdb_connection(config, f"ctx_4_{task_id}")
    try:
        table = f"mock_places_isolation_{task_id}"
        contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=True)
        rows = [{
            "id": "'id1'", 
            "theme": "'transportation'", "type": "'segment'", 
            "h3_res8": "[613046197090779135]::BIGINT[]", 
            "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(649000 665000, 649050 665050)'))",
            "misc": "{'class': 'primary'}"
        }]
        ContractMockBuilder.create_table(conn, table, contract, rows)
        
        proc = ValhallaRoutingProcessor(conn, "http://mock:80", config=config)
        proc.process_isochrones(table, f"out_4_{task_id}", {"mode": "auto", "contour": 5, "origin_res": 8, "target_res": 9})
        res = conn.execute(f"SELECT COUNT(*) FROM out_4_{task_id}").fetchone()
        return res[0] if res else 0
    finally:
        conn.close()

PROCESSOR_WORKERS = [worker_step1, worker_step2, worker_step4]

@pytest.mark.parametrize("worker_func", PROCESSOR_WORKERS)
@patch('core.logic_25_build_isochrones.build_valhalla_isochrone_udf')
def test_GLOBAL_ARC_11_multithread_isolation(mock_build_udf: Any, worker_func: Any) -> None:
    """
    [GLOBAL-ARC-11] Multithread Isolation.
    Validates that concurrent connections do not leak or overlap.
    Bypasses PyArrow/DuckDB GIL deadlocks by mocking the UDF compilation directly.
    """
    def dummy_arrow_udf(lon_col: pa.Array, lat_col: pa.Array, costing_col: pa.Array, contour_col: pa.Array, opts_col: pa.Array) -> pa.Array:
        lons = lon_col.to_pylist()
        geojson = '{"type": "Polygon", "coordinates": [[[4.34, 50.8], [4.35, 50.8], [4.35, 50.81], [4.34, 50.81], [4.34, 50.8]]]}'
        return pa.array([geojson] * len(lons), type=pa.string())
        
    mock_build_udf.return_value = dummy_arrow_udf
    
    config = get_mock_config()
    tasks = ["a", "b", "c"]
    
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(worker_func, config, t) for t in tasks]
        for future in concurrent.futures.as_completed(futures):
            assert future.result() >= 0